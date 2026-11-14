"""Domains a firm shows it controls (professional-presence Requirement 37)."""

import uuid

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.services import firm_domains
from tests.conftest import TEST_DB_URL, requires_pg
from tests.conftest import auth_headers as _auth
from tests.test_api_handles import api_client
from tests.test_firm_handles import _claim_firm, _firm, _firm_agent, _word


@pytest_asyncio.fixture
async def client(session, monkeypatch):
    async for c in api_client(monkeypatch):
        yield c


@pytest.mark.parametrize("raw, expected", [
    ("Okafor.LAW", "okafor.law"),
    ("@okafor.law.", "okafor.law"),
    ("https://okafor.law/about", "okafor.law"),
    ("sub.okafor.co.uk", "sub.okafor.co.uk"),
    ("bücher.de", "xn--bcher-kva.de"),
])
def test_domains_are_normalised(raw, expected):
    assert firm_domains.normalize_domain(raw) == expected


@pytest.mark.parametrize("raw", [
    "localhost", "10.0.0.1", "[::1]", "okafor..law", "-okafor.law", "okafor.123",
    "a" * 64 + ".law", ("a" * 60 + ".") * 5 + "law", "",
])
def test_non_domains_are_refused(raw):
    with pytest.raises(firm_domains.DomainError):
        firm_domains.normalize_domain(raw)


class FakeDns:
    """Stands in for DNS: name -> TXT values, or an exception to raise."""

    def __init__(self):
        self.records: dict[str, list[str] | Exception] = {}

    async def __call__(self, name: str) -> list[str]:
        found = self.records.get(name, [])
        if isinstance(found, Exception):
            raise found
        return found


@pytest.fixture
def dns(monkeypatch):
    fake = FakeDns()
    monkeypatch.setattr(firm_domains, "lookup_txt", fake)
    monkeypatch.setattr("app.api.firm_presence._check_log", {})
    return fake


def _domain() -> str:
    return f"{_word()}.law"


async def _add(client, firm, domain):
    return await client.post(f"/v1/professional/firms/{firm['id']}/domains",
                             headers=_auth(firm["sub"]), json={"domain": domain})


async def _check(client, firm, row):
    return await client.post(f"/v1/professional/firms/{firm['id']}/domains/{row['id']}/check",
                             headers=_auth(firm["sub"]))


requires = requires_pg


@requires_pg
async def test_a_matching_txt_record_verifies_the_domain(client, dns):
    firm = await _firm(client)
    domain = _domain()
    row = (await _add(client, firm, domain)).json()
    assert row["state"] == "pending"
    assert row["record_name"] == f"_recourse.{domain}"
    assert row["record_value"].startswith("recourse-domain=")
    missing = (await _check(client, firm, row)).json()
    assert missing["state"] == "pending" and missing["last_result"] == "no_record"
    dns.records[row["record_name"]] = ["v=spf1 -all"]
    wrong = (await _check(client, firm, row)).json()
    assert wrong["last_result"] == "wrong_value" and "doesn't match" in wrong["message"]
    dns.records[row["record_name"]] = firm_domains.LookupFailed("timeout")
    assert (await _check(client, firm, row)).json()["last_result"] == "dns_unreachable"
    dns.records[row["record_name"]] = ["v=spf1 -all", row["record_value"]]
    verified = (await _check(client, firm, row)).json()
    assert verified["state"] == "verified" and verified["verified_at"]


@requires_pg
async def test_only_one_firm_holds_a_domain_and_each_firm_holds_three(client, dns):
    first, second = await _firm(client), await _firm(client)
    domain = _domain()
    mine = (await _add(client, first, domain)).json()
    theirs = (await _add(client, second, domain)).json()
    dns.records[mine["record_name"]] = [mine["record_value"], theirs["record_value"]]
    assert (await _check(client, first, mine)).json()["state"] == "verified"
    taken = await _check(client, second, theirs)
    assert taken.status_code == 409 and taken.json()["code"] == "domain_taken"
    listed = (await client.get(f"/v1/professional/firms/{second['id']}/domains",
                               headers=_auth(second["sub"]))).json()["domains"]
    assert listed[0]["state"] == "pending" and listed[0]["last_result"] == "taken"
    assert (await _add(client, first, domain)).status_code == 409
    for _ in range(2):
        assert (await _add(client, first, _domain())).status_code == 201
    assert (await _add(client, first, _domain())).status_code == 429
    assert (await _add(client, first, "localhost")).status_code == 422


@requires_pg
async def test_only_a_manager_changes_domains(client, dns):
    firm = await _firm(client)
    row = (await _add(client, firm, _domain())).json()
    stranger = "u_" + uuid.uuid4().hex
    url = f"/v1/professional/firms/{firm['id']}/domains"
    assert (await client.get(url, headers=_auth(stranger))).status_code == 404
    assert (await client.post(url, headers=_auth(stranger), json={"domain": _domain()})
            ).status_code == 404
    assert (await client.post(f"{url}/{row['id']}/check", headers=_auth(stranger))
            ).status_code == 404
    assert (await client.delete(f"{url}/{row['id']}", headers=_auth(stranger))).status_code == 404


@requires_pg
async def test_a_verified_domain_shows_with_the_firms_agents_and_resolves_to_the_firm(client, dns):
    firm = await _firm(client)
    root, domain = _word(), _domain()
    agent = await _firm_agent(client, firm, "Domain desk")
    await _claim_firm(client, firm, root)
    row = (await _add(client, firm, domain)).json()
    dns.records[row["record_name"]] = [row["record_value"]]
    await _check(client, firm, row)
    person = "u_" + uuid.uuid4().hex
    registry = (await client.get("/v1/agent-registry", headers=_auth(person))).json()["agents"]
    mine = next(a for a in registry if a["agent_id"] == agent["agent_id"])
    assert mine["domains"] == [domain] and mine["firm_handle"] == root
    resolved = (await client.get(f"/v1/handles/@{domain}", headers=_auth(person))).json()
    assert resolved["kind"] == "firm" and resolved["firm_handle"] == root
    found = (await client.get("/v1/lawyer-matches", headers=_auth(person),
                              params={"q": f"@{domain}"})).json()["matches"]
    assert [m["agent_id"] for m in found] == [agent["agent_id"]]
    # Removing it hides it at once.
    await client.delete(f"/v1/professional/firms/{firm['id']}/domains/{row['id']}",
                        headers=_auth(firm["sub"]))
    assert (await client.get(f"/v1/handles/@{domain}", headers=_auth(person))).status_code == 404
    registry = (await client.get("/v1/agent-registry", headers=_auth(person))).json()["agents"]
    assert next(a for a in registry if a["agent_id"] == agent["agent_id"])["domains"] == []


@requires_pg
async def test_three_failed_rechecks_a_day_apart_lapse_a_domain(client, dns):
    firm = await _firm(client)
    row = (await _add(client, firm, _domain())).json()
    dns.records[row["record_name"]] = [row["record_value"]]
    await _check(client, firm, row)
    engine = create_async_engine(TEST_DB_URL)
    maker = async_sessionmaker(engine, expire_on_commit=False)

    async def due_now():
        async with engine.begin() as conn:
            await conn.execute(text(
                "UPDATE firm_domains SET next_check_at = now() - interval '1 minute' "
                "WHERE id = :i"), {"i": row["id"]})

    async def state():
        async with engine.connect() as conn:
            return (await conn.execute(text(
                "SELECT state, failed_checks, next_check_at > now() + interval '6 days' "
                "FROM firm_domains WHERE id = :i"), {"i": row["id"]})).one()

    try:
        await due_now()
        async with maker() as session:
            report = await firm_domains.recheck_due(session, limit=1000, lookup=dns)
        assert report["passed"] >= 1
        assert tuple(await state()) == ("verified", 0, True)
        dns.records[row["record_name"]] = []
        for n in (1, 2):
            await due_now()
            async with maker() as session:
                await firm_domains.recheck_due(session, limit=1000, lookup=dns)
            current, failed, _ = await state()
            assert (current, failed) == ("verified", n)
        await due_now()
        async with maker() as session:
            report = await firm_domains.recheck_due(session, limit=1000, lookup=dns)
        assert report["lapsed"] >= 1
        assert (await state())[0] == "lapsed"
        # A lapsed domain no longer resolves; a member's check can restore it.
        person = "u_" + uuid.uuid4().hex
        domain = row["domain"]
        assert (await client.get(f"/v1/handles/@{domain}", headers=_auth(person))
                ).status_code == 404
        dns.records[row["record_name"]] = [row["record_value"]]
        assert (await _check(client, firm, row)).json()["state"] == "verified"
    finally:
        await engine.dispose()


@requires_pg
async def test_domain_checks_are_limited_per_firm(client, dns):
    firm = await _firm(client)
    row = (await _add(client, firm, _domain())).json()
    codes = [(await _check(client, firm, row)).status_code for _ in range(11)]
    assert codes[:10] == [200] * 10 and codes[10] == 429
