"""SMTP delivery. Every STARTTLS session verifies the server certificate."""

from __future__ import annotations

import smtplib
import ssl
from email.message import EmailMessage

from public_site.settings import PublicSettings


def tls_context() -> ssl.SSLContext:
    """A context that checks the server certificate and its hostname."""
    return ssl.create_default_context()


def send_smtp(settings: PublicSettings, message: EmailMessage) -> None:
    """Send one message. A failed handshake never logs in or sends.

    Raises the transport error so the caller can retry or report failure.
    """
    context = tls_context()
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=30) as smtp:
        smtp.starttls(context=context)
        if settings.smtp_user:
            smtp.login(settings.smtp_user, settings.smtp_password)
        smtp.send_message(message)
