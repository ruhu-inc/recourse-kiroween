"""Test fixtures. Integration and property tests run against the local
Postgres+pgvector container (infra/docker-compose.yml). Tables are created
from SQLAlchemy metadata into an isolated test database per session.
"""
# E402: the test auth environment must be set before app modules load settings.
# S105: TEST_AUTH_SECRET is a test-only signing secret, never used by deployments.
# ruff: noqa: E402, S105
import os

# Automated tests authenticate with HS256 tokens signed by this secret. The app
# accepts them only when TEST_AUTH_SECRET is set and the environment is not
# production. Set before any app module reads settings.
TEST_AUTH_SECRET = "test-only-signing-secret-not-for-deployment-0001"
os.environ.setdefault("TEST_AUTH_SECRET", TEST_AUTH_SECRET)
os.environ.setdefault("ENVIRONMENT", "development")
os.environ.setdefault("RECOURSE_DISABLE_ENV_FILE", "1")

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.models import Base

# A non-substantive reply scope that professional replies may carry (task 8.10 unbuilt).
SCOPE = "service_information"
TEST_DB_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+psycopg://recourse:recourse@localhost:5433/recourse_test",
)


def _pg_available() -> bool:
    import socket
    from urllib.parse import urlsplit

    target = urlsplit(TEST_DB_URL)
    host, port = target.hostname or "localhost", target.port or 5432
    try:
        with socket.create_connection((host, port), timeout=1):
            return True
    except OSError:
        return False


requires_pg = pytest.mark.skipif(not _pg_available(), reason="local Postgres not running")


@pytest_asyncio.fixture
async def session() -> AsyncSession:
    engine = create_async_engine(TEST_DB_URL)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    async with maker() as s:
        yield s
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


async def grant_test_mandate(
    session,
    *,
    personal_agent,
    recipients,
    message_types=("service_query",),
    shareable=("jurisdiction",),
    facts=None,
    max_messages=6,
    question="Do you handle this?",
    screened=True,
):
    """Create a matter (with optional confirmed facts) and an active mandate for
    `personal_agent`. Tests use this instead of bypassing the mandate check.

    By default each recipient also holds a CURRENT cleared conflict screening for the
    matter (a human decision recorded directly), so substantive access works. Pass
    `screened=False` to test the mandate (consent) alone."""
    from app.models.inquiry import Fact, Inquiry
    from app.models.network import AgentMandate

    inquiry = Inquiry(owner_user_id=personal_agent.owner_user_id, topic="t")
    session.add(inquiry)
    await session.flush()
    for k, v in (facts or {}).items():
        session.add(Fact(inquiry_id=inquiry.id, key=k, value=v,
                         origin="user_assertion", confirmation_state="confirmed"))
    mandate = AgentMandate(
        grantor_user_id=personal_agent.owner_user_id,
        grantee_agent_id=personal_agent.id,
        matter_id=inquiry.id,
        goal="test",
        question=question,
        allowed_recipient_agent_ids=",".join(r.id for r in recipients),
        allowed_message_types=",".join(message_types),
        shareable_fact_keys=",".join(shareable),
        max_messages=max_messages,
    )
    session.add(mandate)
    await session.commit()
    if screened:
        for recipient in recipients:
            await clear_screening(session, matter_id=inquiry.id,
                                  owner_user_id=personal_agent.owner_user_id,
                                  recipient_agent_id=recipient.id)
    return inquiry, mandate


async def clear_screening(session, *, matter_id, owner_user_id, recipient_agent_id,
                          days=30, parties=(("Test Party", "client"),),
                          decided_by_user_id=None):
    """Record a human-cleared screening directly (the HTTP flow is tested separately)."""
    import uuid as _uuid
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import select as _select

    from app.models.identity import AgentIdentity, Membership
    from app.models.inquiry import Inquiry
    from app.models.screening import CLEARED, ConflictScreening, ScreeningConsent
    from app.services import screening as _screening
    from app.services.authority import PERM_SCREEN

    matter = await session.get(Inquiry, matter_id)
    assert matter is not None, "matter must exist for clear_screening"
    pkg = _screening.build_package(
        matter=matter,
        recipient_agent_id=recipient_agent_id,
        parties=[{"name": n, "role": r} for n, r in parties],
    )
    package = {"purpose": pkg.purpose, "parties": [list(t) for t in pkg.parties]}

    decider_id = decided_by_user_id
    if decider_id is None:
        recipient = await session.get(AgentIdentity, recipient_agent_id)
        if recipient is not None:
            if recipient.owner_user_id is not None:
                decider_id = recipient.owner_user_id
            elif recipient.owner_org_id is not None:
                members = list(
                    (
                        await session.execute(
                            _select(Membership).where(
                                Membership.organisation_id == recipient.owner_org_id,
                                Membership.status == "active",
                            )
                        )
                    ).scalars()
                )
                for m in members:
                    if PERM_SCREEN in {p.strip() for p in m.permissions.split(",") if p.strip()}:
                        decider_id = m.user_id
                        break
                if decider_id is None and members:
                    m0 = members[0]
                    perms = {p.strip() for p in m0.permissions.split(",") if p.strip()}
                    perms.add(PERM_SCREEN)
                    m0.permissions = ",".join(sorted(perms))
                    decider_id = m0.user_id
    if decider_id is None:
        decider_id = owner_user_id

    now = datetime.now(UTC)
    s = ConflictScreening(
        matter_id=matter_id, owner_user_id=owner_user_id,
        recipient_agent_id=recipient_agent_id, client_request_id=_uuid.uuid4().hex,
        state=CLEARED, package=package, package_hash=pkg.package_hash,
        expires_at=now + timedelta(days=days), decided_by_user_id=decider_id,
        decided_at=now, reason_code="no_conflict_found")
    session.add(s)
    await session.flush()
    consent = ScreeningConsent(screening_id=s.id, grantor_user_id=owner_user_id,
                               recipient_agent_id=recipient_agent_id,
                               package_hash=s.package_hash)
    session.add(consent)
    await session.flush()
    s.consent_id = consent.id
    await session.commit()
    return s


async def governed_publish_service(
    session,
    *,
    profile_id: str,
    user_id: str,
    services: str = "Contract review",
    service_mode: str = "human_required",
    review_mode: str = "human_required",
    escalation: str = "none",
    intake: str = "none",
    availability: str = "Contact us",
    mode_overrides: dict[str, str] | None = None,
    scope_override: dict[str, list[str]] | None = None,
    publish: bool = True,
):
    """Build, confirm, simulate, and optionally publish a configuration through
    the governed builder (Requirement 19.5)."""
    import json as _json
    import uuid as _uuid

    from app.models.builder import AgentBuilderDraft
    from app.models.professional import AgentConfiguration
    from app.services import agent_builder as builder

    draft = await builder.load(session, profile_id, user_id)
    await session.commit()
    view = await builder.view(session, draft, user_id)
    if view["state"] == "published":
        view = await builder.apply(
            session,
            profile_id=profile_id,
            user_id=user_id,
            command=builder.BuilderAction(
                action="revise",
                expected_revision=view["revision"],
                operation_id=_uuid.uuid4().hex,
            ),
        )
    fields = {
        "purpose": "Handle approved client enquiries",
        "services": services,
        "intake": intake,
        "availability": availability,
        "service_mode": service_mode,
        "review_mode": review_mode,
        "escalation": escalation,
    }
    for field, text in fields.items():
        cand = await builder.apply(
            session,
            profile_id=profile_id,
            user_id=user_id,
            command=builder.BuilderAction(
                action="say",
                field=field,
                text=text,
                expected_revision=view["revision"],
                operation_id=_uuid.uuid4().hex,
            ),
        )
        view = await builder.apply(
            session,
            profile_id=profile_id,
            user_id=user_id,
            command=builder.BuilderAction(
                action="confirm",
                expected_revision=cand["revision"],
                operation_id=_uuid.uuid4().hex,
            ),
        )
    if mode_overrides is not None or scope_override is not None:
        draft_row = await session.get(AgentBuilderDraft, view["id"])
        assert draft_row is not None
        adv = _json.loads(draft_row.advanced or "{}")
        if mode_overrides is not None:
            adv["mode_overrides"] = dict(mode_overrides)
        if scope_override is not None:
            adv["scope_override"] = dict(scope_override)
        draft_row.advanced = builder.canonical(adv)
        await session.commit()
    view = await builder.apply(
        session,
        profile_id=profile_id,
        user_id=user_id,
        command=builder.BuilderAction(
            action="simulate",
            expected_revision=view["revision"],
            operation_id=_uuid.uuid4().hex,
        ),
    )
    if publish:
        view = await builder.apply(
            session,
            profile_id=profile_id,
            user_id=user_id,
            command=builder.BuilderAction(
                action="publish",
                expected_revision=view["revision"],
                operation_id=_uuid.uuid4().hex,
                expected_hash=view["values_hash"],
            ),
        )
    config = await session.get(AgentConfiguration, view["config"]["id"])
    assert config is not None
    return view, config


async def governed_publish_http(
    client,
    *,
    headers: dict[str, str],
    profile_id: str,
    services: str = "Contract review",
    service_mode: str = "human_required",
    review_mode: str = "human_required",
    escalation: str = "none",
    intake: str = "none",
    availability: str = "Contact us",
    publish: bool = True,
) -> dict:
    """Build, confirm, simulate, and optionally publish over HTTP via the governed builder."""
    import uuid as _uuid

    url = f"/v1/professional/profiles/{profile_id}/builder"
    resp = await client.get(url, headers=headers)
    assert resp.status_code == 200, resp.text
    view = resp.json()
    if view["state"] == "published":
        r = await client.post(
            url,
            headers=headers,
            json={
                "action": "revise",
                "expected_revision": view["revision"],
                "operation_id": _uuid.uuid4().hex,
            },
        )
        assert r.status_code == 200, r.text
        view = r.json()
    for field, text in (
        ("purpose", "Handle approved client enquiries"),
        ("services", services),
        ("intake", intake),
        ("availability", availability),
        ("service_mode", service_mode),
        ("review_mode", review_mode),
        ("escalation", escalation),
    ):
        r = await client.post(
            url,
            headers=headers,
            json={
                "action": "say",
                "field": field,
                "text": text,
                "expected_revision": view["revision"],
                "operation_id": _uuid.uuid4().hex,
            },
        )
        assert r.status_code == 200, r.text
        cand = r.json()
        r = await client.post(
            url,
            headers=headers,
            json={
                "action": "confirm",
                "expected_revision": cand["revision"],
                "operation_id": _uuid.uuid4().hex,
            },
        )
        assert r.status_code == 200, r.text
        view = r.json()
    sim = await client.post(
        url,
        headers=headers,
        json={
            "action": "simulate",
            "expected_revision": view["revision"],
            "operation_id": _uuid.uuid4().hex,
        },
    )
    assert sim.status_code == 200, sim.text
    view = sim.json()
    if publish:
        pub = await client.post(
            url,
            headers=headers,
            json={
                "action": "publish",
                "expected_revision": view["revision"],
                "operation_id": _uuid.uuid4().hex,
                "expected_hash": view["values_hash"],
            },
        )
        assert pub.status_code == 200, pub.text
        view = pub.json()
    return view


async def published_professional(session, *, action_modes, jurisdictions=("j",),
                                 agent_type="firm", escalation_triggers=None):
    """A lawyer user owning a verified profile and a professional agent with a
    PUBLISHED configuration produced through the governed builder.
    Returns (lawyer_user, agent, profile, config)."""
    import uuid as _uuid

    from app.models.identity import AgentIdentity, User
    from app.models.professional import Verification
    from app.services import professional_service as prof

    lawyer = User(auth_subject="lawyer_" + _uuid.uuid4().hex, display_name="Lawyer")
    session.add(lawyer)
    await session.flush()
    agent = AgentIdentity(agent_type=agent_type, owner_user_id=lawyer.id, display_name="Firm")
    session.add(agent)
    await session.flush()
    profile = await prof.create_profile(
        session, owner_user_id=lawyer.id, display_name="Firm",
        jurisdictions=list(jurisdictions), practice_areas=["p"], languages=["en"],
        agent_id=agent.id,
    )
    session.add(Verification(profile_id=profile.id, check_type="bar", reviewer="ops",
                             state="verified"))
    await session.commit()
    kw_list = [
        t["value"]
        for t in (escalation_triggers or [])
        if isinstance(t, dict) and t.get("type") == "keyword" and isinstance(t.get("value"), str)
    ]
    service_mode = action_modes.get("service_query", "human_required")
    review_mode = action_modes.get(
        "review_request", action_modes.get("research_request", "human_required")
    )
    if review_mode == "automatic":
        review_mode = "human_required"
    _, config = await governed_publish_service(
        session,
        profile_id=profile.id,
        user_id=lawyer.id,
        services="Contract review",
        service_mode=service_mode,
        review_mode=review_mode,
        escalation=", ".join(kw_list) if kw_list else "none",
        mode_overrides=action_modes or None,
        publish=True,
    )
    return lawyer, agent, profile, config


async def personal_agent(session):
    import uuid as _uuid

    from app.models.identity import AgentIdentity, User

    user = User(auth_subject="user_" + _uuid.uuid4().hex, display_name="User")
    session.add(user)
    await session.flush()
    agent = AgentIdentity(agent_type="personal", owner_user_id=user.id, display_name="PA")
    session.add(agent)
    await session.commit()
    return agent


async def stage_approved_request(
    session, *, authenticated_agent_id, msg, reply_scope="legal_advice",
):
    """Act as the synthetic client and approve this exact package after clearance."""
    from app.services import disclosures, inbox
    from app.services.task_service import database_time

    try:
        return await inbox.stage_message(
            session, authenticated_agent_id=authenticated_agent_id, msg=msg
        )
    except disclosures.ApprovalNeeded as held:
        row = held.request
        clear = await disclosures.latest(session, row.matter_id, row.recipient_agent_id)
        assert clear and clear.state == "cleared", "fixture needs a human clearance first"
        row.screening_id, row.screening_revision = clear.id, clear.revision
        row.approved_at, row.reply_scope = await database_time(session), reply_scope
        await session.flush()
        return await inbox.stage_message(
            session, authenticated_agent_id=authenticated_agent_id, msg=msg
        )


async def send_approved_request(session, **kwargs):
    row, _ = await stage_approved_request(session, **kwargs)
    await session.commit()
    return row


async def inbound_request(session, *, personal, professional, message_type="service_query",
                          question="Do you handle this?", cid="q1", category=None):
    """Open a thread and send a real mandated request. Returns (thread, message).

    When `category` is given the payload is a JSON object carrying the question
    and a practice-area/category hint (the gate uses the hint for scope; it never
    infers eligibility from the message type alone)."""
    import json as _json

    from app.models.network import NetworkThread
    from app.services.inbox import OutboundMessage
    payload = (_json.dumps({"question": question, "category": category})
               if category is not None else question)
    # The mandate binds the exact payload (a mandate with no question cannot send).
    matter, mandate = await grant_test_mandate(session, personal_agent=personal,
                                          recipients=[professional],
                                          message_types=(message_type,),
                                          question=payload)
    thread = NetworkThread(initiator_agent_id=personal.id, recipient_agent_id=professional.id,
                           matter_id=matter.id)
    session.add(thread)
    await session.commit()
    msg = await send_approved_request(
        session,
        authenticated_agent_id=personal.id,
        msg=OutboundMessage(
            thread_id=thread.id,
            client_message_id=cid,
            recipient_agent_id=professional.id,
            message_type=message_type,
            purpose=message_type,
            payload=payload,
            mandate_id=mandate.id,
        ),
    )
    return thread, msg


@pytest.fixture
def enable_autonomous_release(monkeypatch):
    """Turn the activation flag ON for one test (config/flag-driven, default OFF).
    Never enabled globally or in production paths."""
    from app.core.config import get_settings
    monkeypatch.setenv("AUTONOMOUS_RELEASE_ENABLED", "true")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def auth_headers(sub: str, *, ttl_seconds: int = 600) -> dict[str, str]:
    """Bearer header with a SIGNED, expiring test token for `sub`."""
    import time

    import jwt

    now = int(time.time())
    token = jwt.encode({"sub": sub, "iat": now, "exp": now + ttl_seconds},
                       os.environ["TEST_AUTH_SECRET"], algorithm="HS256")
    return {"Authorization": f"Bearer {token}"}
