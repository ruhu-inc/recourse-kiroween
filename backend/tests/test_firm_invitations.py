# ruff: noqa: F811, E501 - pytest injects shared fixtures by name; request lines read better whole.
"""Firm invitations by email: only the invited, verified email can accept; the
inviter gets exactly the chosen permissions; pending invitations can be
resent and revoked; nothing is sent when mail is not set up."""
from __future__ import annotations

import os
import time
import uuid

import jwt
import pytest
from sqlalchemy import select

from app.core.auth import verified_email
from app.models.identity import FirmInvitation, Membership
from app.services import firm_invitations, invite_mail
from tests.conftest import auth_headers as auth
from tests.conftest import requires_pg
from tests.test_api_professional import client  # noqa: F401


def signed_in_as(sub: str, email: str | None, verified: bool = True) -> dict[str, str]:
    now = int(time.time())
    claims = {"sub": sub, "iat": now, "exp": now + 600}
    if email is not None:
        claims |= {"email": email, "email_verified": verified}
    token = jwt.encode(claims, os.environ["TEST_AUTH_SECRET"], algorithm="HS256")
    return {"Authorization": f"Bearer {token}"}


def test_only_an_explicitly_verified_email_counts() -> None:
    assert verified_email({"email": " Ward@Example.LAW ", "email_verified": True}) == "ward@example.law"
    assert verified_email({"email": "ward@example.law", "email_verified": False}) is None
    assert verified_email({"email": "ward@example.law", "email_verified": "true"}) is None
    assert verified_email({"email": "ward@example.law"}) is None
    assert verified_email({"email": None, "email_verified": True}) is None


def test_invitation_email_names_who_where_and_the_role() -> None:
    msg = invite_mail.compose(invite_mail.InviteEmail(
        to="ward@example.law", firm_name="Hale & Okafor LLP", inviter_name="Amara Okafor",
        role_label="Reviewer", link="https://app.example/?invite=abc"), "Recourse <team@example.com>")
    assert msg["Subject"] == "Amara Okafor invited you to Hale & Okafor LLP on Recourse"
    body = msg.get_content()
    assert "as a Reviewer" in body and "https://app.example/?invite=abc" in body
    assert "works only for this address" in body and "no access to anyone's matters" in body


@pytest.fixture
def mail(monkeypatch):
    from app.core.config import get_settings
    sent: list = []
    monkeypatch.setenv("SMTP_HOST", "smtp.example.test")
    monkeypatch.setenv("SMTP_FROM", "Recourse <team@example.test>")
    monkeypatch.setenv("PUBLIC_APP_URL", "https://app.example.test")
    monkeypatch.setattr(invite_mail, "_send_sync", lambda settings, msg: sent.append(msg))
    get_settings.cache_clear()
    yield sent
    get_settings.cache_clear()


async def _firm(client):
    sub = uuid.uuid4().hex
    headers = auth(sub)
    res = await client.post("/v1/professional/firms", headers=headers, json={"name": "Hale & Okafor LLP"})
    assert res.status_code == 201, res.text
    return headers, res.json()["id"]


@requires_pg
async def test_invite_accept_resend_and_revoke(client, session, mail, monkeypatch):
    manager, org = await _firm(client)
    url = f"/v1/professional/firms/{org}/invitations"

    res = await client.post(url, headers=manager, json={"email": " Ward@Example.law ", "permissions": ["review"]})
    assert res.status_code == 201, res.text
    inv = res.json()
    assert inv["email"] == "ward@example.law" and inv["role"] == "Reviewer"
    assert inv["email_status"] == "sent" and inv["link"] == f"https://app.example.test/?invite={inv['id']}"
    assert len(mail) == 1 and mail[0]["To"] == "ward@example.law"

    # One pending invitation per email; unknown permissions and bad emails are refused.
    assert (await client.post(url, headers=manager, json={"email": "ward@example.law",
                                                           "permissions": ["review"]})).status_code == 409
    assert (await client.post(url, headers=manager, json={"email": "x@y.z",
                                                           "permissions": ["root"]})).status_code == 422
    assert (await client.post(url, headers=manager, json={"email": "not-an-email",
                                                           "permissions": ["review"]})).status_code == 422

    # Only team managers see or change pending invitations.
    stranger = auth(uuid.uuid4().hex)
    assert (await client.get(url, headers=stranger)).status_code == 404
    assert (await client.post(url, headers=stranger, json={"email": "a@b.co",
                                                            "permissions": ["review"]})).status_code == 404
    listed = (await client.get(url, headers=manager)).json()
    assert [i["id"] for i in listed["invitations"]] == [inv["id"]] and listed["email_enabled"] is True

    # Resending straight away is refused, so a double click sends one email.
    resend = f"{url}/{inv['id']}/resend"
    assert (await client.post(resend, headers=manager)).status_code == 409
    monkeypatch.setattr(firm_invitations, "RESEND_AFTER", firm_invitations.RESEND_AFTER * 0)
    assert (await client.post(resend, headers=manager)).json()["send_count"] == 2
    assert len(mail) == 2

    # The invitation grants nothing to anyone else, or to an unverified email.
    accept = f"/v1/professional/invitations/{inv['id']}/accept"
    someone = signed_in_as("someone-else", "other@example.law")
    assert (await client.post(accept, headers=someone)).status_code == 404
    unverified = signed_in_as("ward-sub", "ward@example.law", verified=False)
    assert (await client.get("/v1/professional/invitations/mine", headers=unverified)).json() == {
        "invitations": [], "email_verified": False}
    assert (await client.post(accept, headers=unverified)).status_code == 404

    ward = signed_in_as("ward-sub", "WARD@example.law")
    mine = (await client.get("/v1/professional/invitations/mine", headers=ward)).json()
    assert [(i["id"], i["firm_name"], i["role"]) for i in mine["invitations"]] == [
        (inv["id"], "Hale & Okafor LLP", "Reviewer")]
    joined = await client.post(accept, headers=ward)
    assert joined.status_code == 200 and joined.json()["already_member"] is False
    member = (await session.execute(select(Membership).where(
        Membership.organisation_id == org).where(Membership.role == "staff"))).scalar_one()
    assert member.permissions == "review" and member.status == "active"
    # Used once: accepting again, resending or revoking finds nothing pending.
    assert (await client.post(accept, headers=ward)).status_code == 404
    assert (await client.post(resend, headers=manager)).status_code == 404

    # Revoking a second invitation stops it being accepted.
    second = (await client.post(url, headers=manager, json={"email": "kim@example.law",
                                                            "permissions": ["edit"]})).json()
    assert (await client.post(f"{url}/{second['id']}/revoke", headers=manager)).status_code == 200
    kim = signed_in_as("kim-sub", "kim@example.law")
    assert (await client.post(f"/v1/professional/invitations/{second['id']}/accept",
                              headers=kim)).status_code == 404
    states = {i.email: i.state for i in (await session.execute(select(FirmInvitation))).scalars()}
    assert states == {"ward@example.law": "accepted", "kim@example.law": "revoked"}


@requires_pg
async def test_without_mail_the_invitation_waits_for_a_copied_link(client, monkeypatch):
    from app.core.config import get_settings
    monkeypatch.setenv("SMTP_HOST", "")
    monkeypatch.setenv("PUBLIC_APP_URL", "https://app.example.test")
    get_settings.cache_clear()
    try:
        manager, org = await _firm(client)
        res = await client.post(f"/v1/professional/firms/{org}/invitations", headers=manager,
                                json={"email": "lee@example.law", "permissions": ["edit"]})
        body = res.json()
        assert res.status_code == 201 and body["email_status"] == "email_not_configured"
        assert body["sent_at"] is None and body["link"].endswith(body["id"])
    finally:
        get_settings.cache_clear()
