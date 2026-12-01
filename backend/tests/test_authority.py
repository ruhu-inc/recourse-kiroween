"""Unit and regression tests for unified authority parsing and principal keys (Finding 11)."""
from __future__ import annotations

import uuid
from typing import Any

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.db import session as db_session
from app.main import create_app
from app.models.identity import Membership, Organisation, User
from app.services import authority, firm_service
from app.services import legal_agents as legal_agents_svc
from app.services.professional_service import OwnershipError
from tests.conftest import TEST_DB_URL, auth_headers, requires_pg

# ---------------------------------------------------------------------------
# Pure unit tests (no database required)
# ---------------------------------------------------------------------------


def test_permission_parsing_helpers() -> None:
    assert authority.parse_permissions(None) == frozenset()
    assert authority.parse_permissions("") == frozenset()
    assert authority.parse_permissions("  edit , publish, , review ") == frozenset(
        {"edit", "publish", "review"}
    )
    assert authority.has_permission("edit, publish", "publish")
    assert not authority.has_permission("edit, publish", "manage_team")
    assert authority.has_any_permission("review", ("edit", "review"))
    assert not authority.has_any_permission("intake", ("edit", "review"))


def test_principal_key_parsing_and_normalization() -> None:
    org_short = authority.parse_principal_key("org:firm-123")
    org_long = authority.parse_principal_key("organisation:firm-123")
    assert org_short is not None
    assert org_short == org_long
    assert org_short.kind == authority.PRINCIPAL_ORGANISATION
    assert org_short.id == "firm-123"

    assert authority.normalize_principal_key("org:firm-123") == "organisation:firm-123"
    assert authority.normalize_principal_key("organisation:firm-123") == "organisation:firm-123"
    assert (
        authority.normalize_principal_key("organisation:firm-123", org_prefix="org")
        == "org:firm-123"
    )
    assert authority.principal_keys_match("org:firm-123", "organisation:firm-123")
    assert not authority.principal_keys_match("org:firm-123", "org:firm-456")

    user_parsed = authority.parse_principal_key("user:u-42")
    assert user_parsed is not None
    assert user_parsed.kind == authority.PRINCIPAL_USER
    assert user_parsed.id == "u-42"
    assert authority.normalize_principal_key("user:u-42") == "user:u-42"
    assert authority.principal_keys_match("user:u-42", "user:u-42")
    assert not authority.principal_keys_match("user:u-42", "org:u-42")

    # Malformed keys are rejected cleanly
    for bad in (None, "", "org:", "organisation:", "user:", "team:abc", "no-colon"):
        assert authority.parse_principal_key(bad) is None
        assert authority.normalize_principal_key(bad) is None
        assert not authority.principal_keys_match(bad, "org:abc")


# ---------------------------------------------------------------------------
# PostgreSQL regression tests: inactive/suspended organisations are refused
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def client(session: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setenv("ENVIRONMENT", "development")
    get_settings.cache_clear()

    engine = create_async_engine(TEST_DB_URL)
    maker = async_sessionmaker(engine, expire_on_commit=False)

    async def _override() -> Any:
        async with maker() as s:
            yield s

    app = create_app()
    app.dependency_overrides[db_session.get_session] = _override
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()
    await engine.dispose()
    get_settings.cache_clear()


@requires_pg
@pytest.mark.asyncio
async def test_inactive_organisation_refused_by_authority_legal_agents_and_firm_endpoints(
    session: Any,
    client: AsyncClient,
) -> None:
    sub = f"user_inactive_org_{uuid.uuid4().hex[:8]}"
    user = User(auth_subject=sub, display_name="Firm Member")
    session.add(user)
    await session.flush()

    org = Organisation(name="Suspended Chambers", org_type="firm", status="active")
    session.add(org)
    await session.flush()

    membership = Membership(
        user_id=user.id,
        organisation_id=org.id,
        role="founder",
        permissions="edit,publish,review,manage_team,manage_budget",
        status="active",
    )
    session.add(membership)
    await session.commit()

    short_key = authority.format_org_principal(org.id, short=True)
    long_key = authority.format_org_principal(org.id, short=False)
    assert short_key == f"org:{org.id}"
    assert long_key == f"organisation:{org.id}"

    # While organisation is active, both short and long principal keys are authorized.
    assert await authority.can_act_for_principal(session, user.id, short_key)
    assert await authority.can_act_for_principal(session, user.id, long_key)
    assert await legal_agents_svc._can_act_for_owner_principal(session, user.id, short_key)
    assert await legal_agents_svc._can_act_for_owner_principal(session, user.id, long_key)
    assert await firm_service.member_access(session, org.id, user.id, manage=True) is not None

    # Active firm endpoint succeeds
    res_active = await client.get(
        f"/v1/professional/firms/{org.id}/members",
        headers=auth_headers(sub),
    )
    assert res_active.status_code == 200

    # Suspend / deactivate the organisation
    org.status = "suspended"
    await session.commit()

    # Authority, legal_agents, and firm_service all refuse the suspended organisation
    assert not await authority.can_act_for_principal(session, user.id, short_key)
    assert not await authority.can_act_for_principal(session, user.id, long_key)
    assert not await legal_agents_svc._can_act_for_owner_principal(session, user.id, short_key)
    assert not await legal_agents_svc._can_act_for_owner_principal(session, user.id, long_key)

    with pytest.raises(OwnershipError):
        await firm_service.member_access(session, org.id, user.id, manage=True)

    # Firm endpoint refuses suspended organisation
    res_suspended = await client.get(
        f"/v1/professional/firms/{org.id}/members",
        headers=auth_headers(sub),
    )
    assert res_suspended.status_code in (403, 404)

    # Legal-agent list endpoint exposes nothing for the suspended organisation
    res_agents = await client.get(
        "/v1/legal-agents",
        headers=auth_headers(sub),
    )
    assert res_agents.status_code == 200
    assert res_agents.json()["items"] == []
