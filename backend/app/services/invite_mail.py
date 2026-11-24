"""Sending a firm invitation email.

SMTP keeps this provider-neutral. The message names who invited whom, to which
firm and in what role, and links to the app; the link carries only the
invitation's id, which grants nothing without the matching verified email.
Failures return a stable code, never provider text, and never raise.
"""
from __future__ import annotations

import asyncio
import logging
import smtplib
from dataclasses import dataclass
from email.message import EmailMessage
from urllib.parse import urlencode

from app.core.config import Settings

log = logging.getLogger("recourse.invite_mail")


@dataclass(frozen=True)
class InviteEmail:
    to: str
    firm_name: str
    inviter_name: str
    role_label: str
    link: str


def invitation_link(settings: Settings, invitation_id: str) -> str | None:
    base = settings.public_app_url.strip().rstrip("/")
    return f"{base}/?{urlencode({'invite': invitation_id})}" if base else None


def mail_configured(settings: Settings) -> bool:
    return bool(settings.smtp_host.strip() and settings.smtp_from.strip()
                and settings.public_app_url.strip())


def compose(invite: InviteEmail, sender: str) -> EmailMessage:
    msg = EmailMessage()
    who = invite.inviter_name or "A colleague"
    msg["Subject"] = f"{who} invited you to {invite.firm_name} on Recourse"
    msg["From"] = sender
    msg["To"] = invite.to
    msg.set_content(
        f"{who} invited you to join {invite.firm_name} on Recourse as a {invite.role_label}.\n\n"
        f"Accept the invitation:\n{invite.link}\n\n"
        f"Sign in with this email address ({invite.to}) to accept. The invitation "
        "works only for this address.\n\n"
        "Joining a firm gives no access to anyone's matters.\n\n"
        "If you weren't expecting this, you can ignore it.\n"
    )
    return msg


def _send_sync(settings: Settings, msg: EmailMessage) -> None:
    password = settings.smtp_password.get_secret_value()
    timeout = settings.smtp_timeout_seconds
    # Port 465 is TLS from the start; otherwise STARTTLS is required before
    # any credentials are sent, so a password never crosses in clear text.
    if settings.smtp_port == 465:
        with smtplib.SMTP_SSL(settings.smtp_host, 465, timeout=timeout) as smtp:
            if settings.smtp_username and password:
                smtp.login(settings.smtp_username, password)
            smtp.send_message(msg)
        return
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=timeout) as smtp:
        smtp.ehlo()
        if smtp.has_extn("starttls"):
            smtp.starttls()
            smtp.ehlo()
        elif settings.smtp_username and password:
            raise smtplib.SMTPNotSupportedError("STARTTLS required before login")
        if settings.smtp_username and password:
            smtp.login(settings.smtp_username, password)
        smtp.send_message(msg)


async def send_invitation(settings: Settings, invite: InviteEmail) -> str | None:
    """Send it; return None when sent, or a stable error code."""
    if not mail_configured(settings):
        return "email_not_configured"
    try:
        await asyncio.to_thread(_send_sync, settings, compose(invite, settings.smtp_from))
    except (smtplib.SMTPRecipientsRefused, smtplib.SMTPSenderRefused):
        return "email_refused"
    except (smtplib.SMTPException, OSError) as exc:
        log.warning("invitation email not sent: %s", exc.__class__.__name__)
        return "email_failed"
    return None
