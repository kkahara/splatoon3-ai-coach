"""STARTTLS verifies the server certificate before any login or send."""

from __future__ import annotations

import ssl
from email.message import EmailMessage

import pytest
from public_site.admin_alerts import AdminAlertSender
from public_site.contact import ContactFields, deliver_contact
from public_site.errors import CONTACT_MAIL_FAILED, RequestRejected
from public_site.mail import send_smtp
from public_site.models import Submission
from public_site.notices import NoticeSender
from public_site.settings import PublicSettings


class _FlakySMTP:
    """First handshake fails. A later one records the context and sends."""

    contexts: list[ssl.SSLContext] = []
    logins: list[str] = []
    sent: list[EmailMessage] = []
    fail_once = True

    def __init__(self, *_args, **_kwargs) -> None:
        self._failed = False

    def __enter__(self) -> _FlakySMTP:
        return self

    def __exit__(self, *_args) -> bool:
        return False

    def starttls(self, context: ssl.SSLContext | None = None) -> None:
        if context is None:
            raise AssertionError("STARTTLS received no certificate context")
        if self.fail_once and not type(self).contexts:
            type(self).contexts.append(context)
            raise ssl.SSLError("handshake failed")
        type(self).contexts.append(context)

    def login(self, user: str, _password: str) -> None:
        type(self).logins.append(user)

    def send_message(self, message: EmailMessage) -> None:
        type(self).sent.append(message)


def _settings(tmp_path, **extra) -> PublicSettings:
    root = tmp_path / "public"
    root.mkdir(parents=True, exist_ok=True)
    values = {
        "root": root,
        "config_path": root / "missing.yaml",
        "static_dir": tmp_path / "no-dist",
        "dev_mode": True,
        "smtp_host": "smtp.example",
        "smtp_port": 587,
        "smtp_user": "coach",
        "smtp_password": "secret",
        "smtp_from": "coach@example.com",
        "contact_to": "ops@example.com",
        "admin_alert_to": ("ops@example.com",),
        "public_base_url": "http://coach.example",
    }
    values.update(extra)
    return PublicSettings(**values)


def _reset() -> None:
    _FlakySMTP.contexts = []
    _FlakySMTP.logins = []
    _FlakySMTP.sent = []
    _FlakySMTP.fail_once = True


def test_failed_handshake_does_not_send_and_retry_uses_a_verified_context(
    tmp_path, monkeypatch
) -> None:
    _reset()
    monkeypatch.setattr("public_site.mail.smtplib.SMTP", _FlakySMTP)
    message = EmailMessage()
    message["To"] = "player@example.com"
    message.set_content("hello")
    settings = _settings(tmp_path)
    with pytest.raises(ssl.SSLError):
        send_smtp(settings, message)
    assert _FlakySMTP.logins == []
    assert _FlakySMTP.sent == []
    _FlakySMTP.fail_once = False
    send_smtp(settings, message)
    assert _FlakySMTP.logins == ["coach"]
    assert len(_FlakySMTP.sent) == 1
    for context in _FlakySMTP.contexts:
        assert context.verify_mode == ssl.CERT_REQUIRED
        assert context.check_hostname is True


def test_contact_reports_a_failed_handshake_and_retries(
    tmp_path, monkeypatch
) -> None:
    _reset()
    monkeypatch.setattr("public_site.mail.smtplib.SMTP", _FlakySMTP)
    settings = _settings(tmp_path)
    fields = ContactFields(
        reason="technical",
        name="Rin",
        email="rin@example.com",
        message="The upload page failed.",
        reference="",
    )
    with pytest.raises(RequestRejected) as raised:
        deliver_contact(settings, fields)
    assert raised.value.status_code == 502
    assert raised.value.detail == CONTACT_MAIL_FAILED
    assert _FlakySMTP.logins == []
    _FlakySMTP.fail_once = False
    deliver_contact(settings, fields)
    assert _FlakySMTP.logins == ["coach"]
    assert len(_FlakySMTP.sent) == 1


def test_notice_and_admin_alert_use_the_verified_transport(
    tmp_path, monkeypatch
) -> None:
    _reset()
    _FlakySMTP.fail_once = False
    monkeypatch.setattr("public_site.mail.smtplib.SMTP", _FlakySMTP)
    settings = _settings(tmp_path)
    submission = Submission(
        id="abc",
        access_token_hash="hash",
        email="player@example.com",
        created_at="2026-12-06T00:00:00Z",
        updated_at="2026-12-06T00:00:00Z",
        expires_at="2026-12-20T00:00:00Z",
    )
    NoticeSender(settings).deliver(submission, "received", "token")
    AdminAlertSender(settings).send(
        {
            "submission_id": "abc",
            "payment_state": "paid",
            "voucher_state": None,
            "reference": "R-1",
        }
    )
    assert len(_FlakySMTP.sent) == 2
    assert all(item.verify_mode == ssl.CERT_REQUIRED for item in _FlakySMTP.contexts)
