"""Public profile pages at /@handle (professional-presence Requirement 36)."""

import re
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.services import firm_domains
from tests.conftest import TEST_DB_URL, requires_pg
from tests.conftest import auth_headers as _auth
from tests.test_api_handles import _claim, _draft, api_client
from tests.test_api_network import _publish_professional
from tests.test_firm_handles import _claim_firm, _firm, _firm_agent, _word

pytestmark = requires_pg


@pytest_asyncio.fixture
async def client(session, monkeypatch):
    async for c in api_client(monkeypatch):
        yield c


@pytest.fixture(autouse=True)
def _fresh_limits(monkeypatch):
    monkeypatch.setattr("app.api.public_pages._page_log", {})


async def _published(client, name):
    agent = await _publish_professional(client, name=name)
    me = {"sub": agent["sub"], "id": agent["profile_id"]}
    profile = (await client.get("/v1/profiles/mine", headers=_auth(agent["sub"]))).json()[0]
    assert profile["handle_state"] == "active"
    return {**agent, "handle": profile["handle"], "me": me}


async def _sql(statement: str, **params):
    engine = create_async_engine(TEST_DB_URL)
    async with engine.begin() as conn:
        await conn.execute(text(statement), params)
    await engine.dispose()


async def test_an_agent_page_shows_who_it_is_and_nothing_private(client):
    agent = await _published(client, "Adaeze Housing Desk")
    page = await client.get(f"/@{agent['handle']}")
    assert page.status_code == 200
    body = page.text
    assert "Adaeze Housing Desk" in body and f"@{agent['handle']}" in body
    assert "AI agent for" in body and "Verified" in body and "lagos" in body
    assert f'href="/?agent=%40{agent["handle"]}"' in body
    assert f'<link rel="canonical" href="http://test/@{agent["handle"]}">' in body
    assert 'property="og:title"' in body and 'name="twitter:card"' in body
    for private in (agent["profile_id"], agent["agent_id"], agent["sub"], "bar", "evidence"):
        assert private not in body
    assert "<script" not in body.lower()
    assert "default-src 'none'" in page.headers["content-security-policy"]
    assert page.headers["x-robots-tag"] == "noindex"
    assert page.headers["cache-control"].startswith("public")


async def test_a_moved_handle_redirects_and_every_unavailable_case_is_the_same_page(client):
    agent = await _published(client, "Rename Desk")
    new = _word()
    assert (await _claim(client, agent["me"], new)).status_code == 200
    moved = await client.get(f"/@{agent['handle']}", follow_redirects=False)
    assert moved.status_code == 301 and moved.headers["location"] == f"/@{new}"
    draft = await _draft(client, "Draft " + _word())
    bodies = set()
    for handle in ("never-claimed-" + _word(), draft["handle"], "admin", "x"):
        page = await client.get(f"/@{handle}")
        assert page.status_code == 404 and "isn't available" in page.text
        assert page.headers["x-robots-tag"] == "noindex"
        assert page.headers["cache-control"].startswith("no-store")
        bodies.add(page.text)
    # A lapsed verification takes the page down at once, with the same answer.
    await _sql("UPDATE verifications SET expires_at = '2000-01-01' WHERE profile_id = :p",
               p=agent["profile_id"])
    gone = await client.get(f"/@{new}")
    assert gone.status_code == 404
    bodies.add(gone.text)
    assert len(bodies) == 1


async def test_values_are_escaped_and_pages_are_indexable_only_when_allowed(client, monkeypatch):
    agent = await _published(client, 'Desk <img src=x onerror="alert(1)">')
    body = (await client.get(f"/@{agent['handle']}")).text
    assert "<img" not in body and "&lt;img src=x onerror=&quot;alert(1)&quot;&gt;" in body
    monkeypatch.setenv("PUBLIC_PROFILES_INDEXABLE", "true")
    monkeypatch.setenv("PUBLIC_APP_URL", "https://recourse.example/")
    from app.core.config import get_settings
    get_settings.cache_clear()
    page = await client.get(f"/@{agent['handle']}")
    assert "x-robots-tag" not in page.headers
    assert f'href="https://recourse.example/@{agent["handle"]}"' in page.text
    get_settings.cache_clear()


async def test_a_firm_page_lists_its_listed_agents_and_a_domain_opens_it(client, monkeypatch):
    firm = await _firm(client, name="Okafor & Partners")
    root = _word()
    await _firm_agent(client, firm, "Tenancy desk")
    await _firm_agent(client, firm, "Draft desk", publish=False)
    await _claim_firm(client, firm, root)
    page = await client.get(f"/@{root}")
    assert page.status_code == 200
    assert "Okafor &amp; Partners" in page.text and "Tenancy desk" in page.text
    assert "Draft desk" not in page.text
    agent_links = re.findall(r'<a href="/@([a-z0-9-]+)">Tenancy desk assistant</a>', page.text)
    assert len(agent_links) == 1
    agent_page = (await client.get(f"/@{agent_links[0]}")).text
    assert f'<a href="/@{root}">@{root}</a>' in agent_page
    domain = f"{_word()}.law"
    row = (await client.post(f"/v1/professional/firms/{firm['id']}/domains",
                             headers=_auth(firm["sub"]), json={"domain": domain})).json()

    async def fake(name):
        return [row["record_value"]] if name == row["record_name"] else []

    monkeypatch.setattr(firm_domains, "lookup_txt", fake)
    await client.post(f"/v1/professional/firms/{firm['id']}/domains/{row['id']}/check",
                      headers=_auth(firm["sub"]))
    by_domain = await client.get(f"/@{domain}")
    assert by_domain.status_code == 200 and "Tenancy desk" in by_domain.text
    assert f"controls the domain {domain}" in by_domain.text
    assert f"controls the domain {domain}" in (await client.get(f"/@{agent_links[0]}")).text


async def test_pages_need_no_sign_in_and_are_rate_limited(client, monkeypatch):
    agent = await _published(client, "Busy Desk")
    monkeypatch.setattr("app.api.public_pages._PAGES_PER_MINUTE", 3)
    headers = {"x-forwarded-for": f"203.0.113.{uuid.uuid4().int % 250}"}
    codes = [(await client.get(f"/@{agent['handle']}", headers=headers)).status_code
             for _ in range(4)]
    assert codes == [200, 200, 200, 429]
    other = {"x-forwarded-for": "198.51.100.7"}
    assert (await client.get(f"/@{agent['handle']}", headers=other)).status_code == 200
