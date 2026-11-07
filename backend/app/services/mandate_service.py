"""Consented disclosure preview and mandate grant (R13, docs/08 section 5).

Before any mandate is granted or message sent, the user must see EXACTLY what
will be shared and confirm it. This service builds that disclosure package and
binds it to a hash, so the grant can prove the user confirmed the same package:
- Recipients are resolved from the real verified registry only: a professional
  agent with a currently-published configuration AND current verification. An
  unverified or unpublished agent is refused (no hardcoded recipient).
- The jurisdiction comes from the matter record, server-side. If the matter has
  no jurisdiction the preview is refused; the UI must obtain one first.
- The exact question to be asked is part of the package: the user types/confirms
  it in the preview, so they consent to exactly what is sent. The send refuses a
  payload whose question differs from the previewed/granted one.
- Shared facts are resolved from the matter's CONFIRMED facts only. A requested
  key that is not a confirmed fact is refused — candidate/unconfirmed facts can
  never be shared.
- The preview is stored with a canonical hash over the exact disclosed content
  (recipients + their verification, message types, fact keys AND values,
  jurisdiction, question, budget). The grant recomputes the package from live
  state and compares the hash; any drift (a corrected fact value, a recipient
  that lost verification, a changed recipient set) invalidates the preview ->
  409 stale. Only on an explicit grant of a matching, still-open preview is the
  mandate created, and its shareable_fact_keys / allowed recipients / bound
  question equal exactly what was previewed.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.identity import AgentIdentity, Organisation, User
from app.models.inquiry import Fact, Inquiry
from app.models.network import AgentMandate, MandatePreview
from app.models.professional import LawyerProfile
from app.services import professional_service as prof_svc
from app.services.inquiry_service import _load_owned

OPEN = "open"
CONSUMED = "consumed"
STALE = "stale"


class PreviewError(RuntimeError):
    """The requested disclosure cannot be previewed (bad scope/recipient/fact)."""


class OwnershipError(RuntimeError):
    """The caller does not own the grantee agent or the matter."""


class StalePreviewError(RuntimeError):
    """Live state no longer matches the confirmed preview; re-preview required."""


@dataclass(frozen=True)
class RecipientView:
    agent_id: str
    display_name: str
    agent_type: str                 # lawyer | firm
    owner_display_name: str
    verified: bool
    jurisdictions: tuple[str, ...]
    practice_areas: tuple[str, ...]


@dataclass(frozen=True)
class SharedFactView:
    key: str
    value: str                      # the current CONFIRMED value
    confirmation_state: str         # always "confirmed" in a valid package


@dataclass(frozen=True)
class DisclosurePackage:
    grantee_agent_id: str
    matter_id: str
    goal: str
    question: str
    message_types: tuple[str, ...]
    recipients: tuple[RecipientView, ...]
    jurisdiction: str
    shared_facts: tuple[SharedFactView, ...]
    max_messages: int
    max_hop_depth: int
    max_tokens: int
    max_cost_usd_nanos: int
    max_model_calls: int
    preview_hash: str = field(default="")


async def _owned_agent(session: AsyncSession, agent_id: str, user_id: str) -> AgentIdentity:
    agent = await session.get(AgentIdentity, agent_id)
    if agent is None or agent.owner_user_id != user_id:
        raise OwnershipError("grantee agent is not owned by the caller")
    return agent


async def _owned_matter(session: AsyncSession, matter_id: str, user_id: str) -> Inquiry:
    from app.services.inquiry_service import OwnershipError as InquiryOwnershipError

    try:
        return await _load_owned(session, matter_id, user_id, lock=True)
    except InquiryOwnershipError as exc:
        raise OwnershipError("matter is not owned by the caller") from exc


async def _owner_display_name(session: AsyncSession, agent: AgentIdentity) -> str:
    """The accountable principal's display name, shown to the user so the reply
    always names who stands behind the professional agent (steering: every
    public agent identifies as AI and names its owner)."""
    if agent.owner_org_id:
        org = await session.get(Organisation, agent.owner_org_id)
        return org.name if org else "Unknown organisation"
    if agent.owner_user_id:
        user = await session.get(User, agent.owner_user_id)
        return user.display_name if user else "Unknown owner"
    return "Unknown owner"


async def _resolve_recipient(
    session: AsyncSession, recipient_agent_id: str
) -> RecipientView:
    """Resolve a recipient from the verified registry only. Refuse any agent that
    is not a professional with a current published config AND current
    verification."""
    agent = await session.get(AgentIdentity, recipient_agent_id)
    if agent is None or agent.agent_type not in ("lawyer", "firm"):
        raise PreviewError(f"recipient {recipient_agent_id} is not a professional agent")
    config = await prof_svc.published_config_for_agent(session, agent.id)
    if config is None:
        raise PreviewError(f"recipient {recipient_agent_id} has no published configuration")
    profile = await session.get(LawyerProfile, config.profile_id)
    if profile is None or not await prof_svc.is_verified(session, profile.id):
        raise PreviewError(f"recipient {recipient_agent_id} is not currently verified")
    owner_name = await _owner_display_name(session, agent)
    return RecipientView(
        agent_id=agent.id,
        display_name=config.display_name,
        agent_type=agent.agent_type,
        owner_display_name=owner_name,
        verified=True,
        jurisdictions=tuple(j for j in config.allowed_jurisdictions.split(",") if j),
        practice_areas=tuple(p for p in config.practice_areas.split(",") if p),
    )


async def _confirmed_facts(session: AsyncSession, matter_id: str) -> dict[str, str]:
    rows = (
        await session.execute(
            select(Fact).where(
                Fact.inquiry_id == matter_id,
                Fact.confirmation_state == "confirmed",
            )
        )
    ).scalars().all()
    return {f.key: f.value for f in rows}


def _canonical_hash(
    *,
    grantee_agent_id: str,
    matter_id: str,
    goal: str,
    question: str,
    message_types: tuple[str, ...],
    recipients: tuple[RecipientView, ...],
    jurisdiction: str,
    shared_facts: tuple[SharedFactView, ...],
    max_messages: int,
    max_hop_depth: int,
    max_tokens: int,
    max_cost_usd_nanos: int,
    max_model_calls: int | None = None,
) -> str:
    """Hash the exact content the user confirmed. Any change to a fact VALUE, a
    recipient id or its verification, the fact-key set, the jurisdiction, the
    question, the message types or the budget changes the hash and invalidates
    the preview."""
    canonical = {
        "grantee_agent_id": grantee_agent_id,
        "matter_id": matter_id,
        "goal": goal,
        "question": question,
        "message_types": sorted(message_types),
        "recipients": [
            {"agent_id": r.agent_id, "verified": r.verified}
            for r in sorted(recipients, key=lambda r: r.agent_id)
        ],
        "jurisdiction": jurisdiction,
        "shared_facts": sorted(
            ({"key": f.key, "value": f.value} for f in shared_facts),
            key=lambda d: d["key"],
        ),
        "max_messages": max_messages,
        "max_hop_depth": max_hop_depth,
        "max_tokens": max_tokens,
        "max_cost_usd_nanos": max_cost_usd_nanos,
    }
    if max_model_calls is not None:
        canonical["max_model_calls"] = max_model_calls
    blob = json.dumps(canonical, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode()).hexdigest()


async def build_package(
    session: AsyncSession,
    *,
    user_id: str,
    grantee_agent_id: str,
    matter_id: str,
    goal: str,
    question: str,
    recipient_agent_ids: list[str],
    message_types: list[str],
    requested_fact_keys: list[str],
    max_messages: int,
    max_hop_depth: int,
    max_tokens: int | None = None,
    max_cost_usd_nanos: int | None = None,
    max_model_calls: int | None = None,
) -> DisclosurePackage:
    """Build the disclosure package from live state and compute its hash. Raises
    on ownership, missing jurisdiction, missing question, unverified recipient or
    non-confirmed fact. Does NOT persist and does NOT grant anything."""
    await _owned_agent(session, grantee_agent_id, user_id)
    matter = await _owned_matter(session, matter_id, user_id)
    if max_messages < 0 or not 0 <= max_hop_depth <= 32:
        raise PreviewError("invalid message or delegation allowance")
    settings = get_settings()
    tokens = settings.task_default_max_tokens if max_tokens is None else max_tokens
    cost = (settings.task_default_max_cost_usd_nanos
            if max_cost_usd_nanos is None else max_cost_usd_nanos)
    calls = settings.task_default_max_model_calls if max_model_calls is None else max_model_calls
    if type(calls) is not int or not 0 <= calls <= 1000000:
        raise PreviewError("invalid model-call budget")
    if not 0 <= tokens <= 1000000000 or not 0 <= cost <= 1000000000000:
        raise PreviewError("invalid model budget")
    if not recipient_agent_ids:
        raise PreviewError("at least one recipient is required")
    if not message_types:
        raise PreviewError("at least one message type is required")
    question = (question or "").strip()
    if not question:
        raise PreviewError("a question is required; type what to ask the professional")
    # Jurisdiction comes from the matter, never the client. Refuse if absent.
    jurisdiction = (matter.jurisdiction or "").strip()
    if not jurisdiction:
        raise PreviewError("matter has no jurisdiction; set it before contacting a professional")
    recipients = tuple(
        [await _resolve_recipient(session, rid) for rid in sorted(set(recipient_agent_ids))]
    )
    confirmed = await _confirmed_facts(session, matter_id)
    shared: list[SharedFactView] = []
    for key in sorted(set(requested_fact_keys)):
        if key not in confirmed:
            # Either unknown or only a candidate/unconfirmed fact: never shared.
            raise PreviewError(f"fact '{key}' is not a confirmed fact and cannot be shared")
        shared.append(
            SharedFactView(key=key, value=confirmed[key], confirmation_state="confirmed")
        )
    shared_facts = tuple(shared)
    message_types_t = tuple(sorted(set(message_types)))
    preview_hash = _canonical_hash(
        grantee_agent_id=grantee_agent_id, matter_id=matter_id, goal=goal, question=question,
        message_types=message_types_t, recipients=recipients, jurisdiction=jurisdiction,
        shared_facts=shared_facts, max_messages=max_messages, max_hop_depth=max_hop_depth,
        max_tokens=tokens, max_cost_usd_nanos=cost,
        max_model_calls=calls,
    )
    return DisclosurePackage(
        grantee_agent_id=grantee_agent_id, matter_id=matter_id, goal=goal, question=question,
        message_types=message_types_t, recipients=recipients, jurisdiction=jurisdiction,
        shared_facts=shared_facts, max_messages=max_messages, max_hop_depth=max_hop_depth,
        max_tokens=tokens, max_cost_usd_nanos=cost,
        max_model_calls=calls,
        preview_hash=preview_hash,
    )


async def create_preview(
    session: AsyncSession,
    *,
    user_id: str,
    grantee_agent_id: str,
    matter_id: str,
    goal: str,
    question: str,
    recipient_agent_ids: list[str],
    message_types: list[str],
    requested_fact_keys: list[str],
    max_messages: int,
    max_hop_depth: int,
    max_tokens: int | None = None,
    max_cost_usd_nanos: int | None = None,
    max_model_calls: int | None = None,
) -> DisclosurePackage:
    """Build and persist a single-use preview. Returns the package with its hash."""
    pkg = await build_package(
        session, user_id=user_id, grantee_agent_id=grantee_agent_id, matter_id=matter_id,
        goal=goal, question=question, recipient_agent_ids=recipient_agent_ids,
        message_types=message_types, requested_fact_keys=requested_fact_keys,
        max_messages=max_messages, max_hop_depth=max_hop_depth,
        max_tokens=max_tokens, max_cost_usd_nanos=max_cost_usd_nanos,
        max_model_calls=max_model_calls,
    )
    # Repeated previews of the same package share one open confirmation. The
    # matter lock held by build_package also serialises concurrent previews.
    existing = (
        await session.execute(
            select(MandatePreview).where(
                MandatePreview.grantor_user_id == user_id,
                MandatePreview.preview_hash == pkg.preview_hash,
                MandatePreview.state == OPEN,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        await session.commit()
        return pkg
    preview = MandatePreview(
        grantor_user_id=user_id, grantee_agent_id=pkg.grantee_agent_id,
        matter_id=pkg.matter_id, goal=pkg.goal, question=pkg.question,
        allowed_recipient_agent_ids=",".join(r.agent_id for r in pkg.recipients),
        allowed_message_types=",".join(pkg.message_types),
        shareable_fact_keys=",".join(f.key for f in pkg.shared_facts),
        max_messages=pkg.max_messages, max_hop_depth=pkg.max_hop_depth,
        max_tokens=pkg.max_tokens, max_cost_usd_nanos=pkg.max_cost_usd_nanos,
        max_model_calls=pkg.max_model_calls,
        jurisdiction=pkg.jurisdiction, preview_hash=pkg.preview_hash, state=OPEN,
    )
    session.add(preview)
    await session.commit()
    return pkg


async def grant_from_preview(
    session: AsyncSession,
    *,
    user_id: str,
    preview_hash: str,
) -> AgentMandate:
    """Grant a mandate from an open preview, only if live state still matches it.
    Recomputes the disclosure package and refuses (409 stale) if the hash drifted
    since the preview was shown. The mandate's recipients, shareable fact keys
    and bound question equal EXACTLY what the user previewed.
    """
    preview = (
        await session.execute(
            select(MandatePreview).where(
                MandatePreview.preview_hash == preview_hash,
                MandatePreview.grantor_user_id == user_id,
                MandatePreview.state == OPEN,
            )
        )
    ).scalar_one_or_none()
    if preview is None:
        raise StalePreviewError("no open preview matches this hash")
    # Lock in the same order as correction/send: matter, then dependent rows.
    await _owned_matter(session, preview.matter_id, user_id)
    preview = (
        await session.execute(
            select(MandatePreview).where(
                MandatePreview.preview_hash == preview_hash,
                MandatePreview.grantor_user_id == user_id,
                MandatePreview.state == OPEN,
            ).with_for_update().execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if preview is None:
        raise StalePreviewError("no open preview matches this hash")
    recipient_ids = [r for r in preview.allowed_recipient_agent_ids.split(",") if r]
    message_types = [m for m in preview.allowed_message_types.split(",") if m]
    fact_keys = [k for k in preview.shareable_fact_keys.split(",") if k]
    if preview.max_model_calls is None:
        raise StalePreviewError("preview lacks an explicit model-call limit; review a new preview")
    # Re-derive the package from LIVE state. A corrected fact value, a recipient
    # that lost verification or a missing jurisdiction all change the hash.
    try:
        current = await build_package(
            session, user_id=user_id, grantee_agent_id=preview.grantee_agent_id,
            matter_id=preview.matter_id, goal=preview.goal, question=preview.question,
            recipient_agent_ids=recipient_ids, message_types=message_types,
            requested_fact_keys=fact_keys, max_messages=preview.max_messages,
            max_hop_depth=preview.max_hop_depth,
            max_tokens=preview.max_tokens, max_cost_usd_nanos=preview.max_cost_usd_nanos,
            max_model_calls=preview.max_model_calls,
        )
    except (PreviewError, OwnershipError) as exc:
        raise StalePreviewError(f"preview no longer valid: {exc}") from exc
    if current.preview_hash != preview.preview_hash:
        raise StalePreviewError("facts or recipients changed since the preview")
    mandate = AgentMandate(
        grantor_user_id=user_id,
        grantee_agent_id=preview.grantee_agent_id,
        matter_id=preview.matter_id,
        goal=preview.goal,
        question=current.question,
        allowed_recipient_agent_ids=",".join(r.agent_id for r in current.recipients),
        allowed_message_types=",".join(current.message_types),
        shareable_fact_keys=",".join(f.key for f in current.shared_facts),
        max_messages=current.max_messages,
        max_hop_depth=current.max_hop_depth,
        max_tokens=current.max_tokens, max_cost_usd_nanos=current.max_cost_usd_nanos,
        max_model_calls=current.max_model_calls,
    )
    session.add(mandate)
    await session.flush()
    from app.services import task_service

    await task_service.coordination_task(session, mandate)
    preview.state = CONSUMED
    await session.commit()
    return mandate
