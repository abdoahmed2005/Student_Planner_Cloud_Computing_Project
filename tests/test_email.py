"""Tests for the SMTP email service.

The suite never opens a real connection: ``FakeSMTP`` records exactly how the
service connects, authenticates, and builds messages.
"""

from __future__ import annotations

import base64

from app.models import User
from app.services import email_service
from app.services.email_service import EmailResult


class FakeSMTP:
    """Minimal SMTP double that records the conversation."""

    instances: list["FakeSMTP"] = []

    def __init__(self, host, port, timeout=None, context=None):
        self.host = host
        self.port = port
        self.timeout = timeout
        self.context = context
        self.started_tls = False
        self.auth_commands: list[tuple[str, str]] = []
        self.esmtp_features: dict[str, str] = {}
        self.message = None
        self.quit_called = False
        self.closed = False
        self.auth_response = 235
        self._login_step = 0
        FakeSMTP.instances.append(self)

    def ehlo(self):
        self.esmtp_features = {"auth": "PLAIN LOGIN"}

    def starttls(self, context=None):
        self.started_tls = True

    def docmd(self, command, args=""):
        self.auth_commands.append((command, args))
        if command != "AUTH":
            if self._login_step == 1:
                self._login_step = 2
                return 334, b"Password:"
            return self.auth_response, b"auth-result"
        if args.startswith("PLAIN"):
            return self.auth_response, b"auth-result"
        if args == "LOGIN":
            self._login_step = 1
            return 334, b"Username:"
        return 500, b"unsupported"

    def send_message(self, message):
        self.message = message

    def quit(self):
        self.quit_called = True

    def close(self):
        self.closed = True


def _configure(app, **overrides):
    settings = {
        "MAIL_SERVER": "smtp.example.com",
        "MAIL_PORT": 587,
        "MAIL_USERNAME": "mailer@example.com",
        "MAIL_PASSWORD": "app-password",
        "MAIL_USE_TLS": True,
        "MAIL_USE_SSL": False,
        "MAIL_MAX_ATTEMPTS": 1,
        "MAIL_DEFAULT_SENDER": "StudyHub <no-reply@example.com>",
    }
    settings.update(overrides)
    app.config.update(settings)
    FakeSMTP.instances.clear()


def _plain_token(smtp: FakeSMTP) -> bytes:
    _, args = next(item for item in smtp.auth_commands if item[1].startswith("PLAIN"))
    return base64.b64decode(args.split(" ", 1)[1])


def test_console_mode_logs_full_message_without_connecting(app, caplog):
    app.config["MAIL_SERVER"] = ""
    caplog.set_level("WARNING")

    result = email_service.send_email(
        "student@example.com", "Reset link", "Open https://example.com/reset"
    )

    assert result.ok is True
    assert result.mode == "console"
    assert "console mode" in caplog.text
    assert "student@example.com" in caplog.text
    assert "https://example.com/reset" in caplog.text


def test_send_uses_starttls_and_auth_plain(app, monkeypatch):
    _configure(app)
    monkeypatch.setattr(email_service.smtplib, "SMTP", FakeSMTP)

    result = email_service.send_email(
        "student@example.com", "Reset link", "Body"
    )

    assert result.ok is True
    assert result.mode == "smtp"
    smtp = FakeSMTP.instances[-1]
    assert (smtp.host, smtp.port) == ("smtp.example.com", 587)
    assert smtp.started_tls is True
    assert b"\0mailer@example.com\0app-password" in _plain_token(smtp)
    assert smtp.message["To"] == "student@example.com"
    assert smtp.message["Subject"] == "Reset link"
    assert smtp.message["Date"]
    assert smtp.message["Message-ID"]
    assert smtp.quit_called is True


def test_implicit_tls_skips_starttls(app, monkeypatch):
    _configure(app, MAIL_PORT=465, MAIL_USE_SSL=True, MAIL_USE_TLS=False)
    monkeypatch.setattr(email_service.smtplib, "SMTP_SSL", FakeSMTP)

    result = email_service.send_email("student@example.com", "Reset", "Body")

    assert result.ok is True
    smtp = FakeSMTP.instances[-1]
    assert smtp.port == 465
    assert smtp.started_tls is False


def test_message_contains_plain_text_and_html_parts(app, monkeypatch):
    _configure(app)
    monkeypatch.setattr(email_service.smtplib, "SMTP", FakeSMTP)

    email_service.send_email(
        "student@example.com",
        "Reset",
        "Plain body",
        "<p>HTML body</p>",
    )

    message = FakeSMTP.instances[-1].message
    assert message.is_multipart() is True
    text_part = message.get_body(preferencelist=("plain",))
    html_part = message.get_body(preferencelist=("html",))
    assert "Plain body" in text_part.get_content()
    assert "<p>HTML body</p>" in html_part.get_content()


def test_gmail_app_password_display_spaces_are_ignored(app, monkeypatch):
    _configure(app, MAIL_PASSWORD="abcd efgh ijkl mnop")
    monkeypatch.setattr(email_service.smtplib, "SMTP", FakeSMTP)

    email_service.send_email("student@example.com", "Reset", "Body")

    token = _plain_token(FakeSMTP.instances[-1])
    assert b"\0mailer@example.com\0abcdefghijklmnop" in token


def test_auth_failure_returns_real_535_detail(app, monkeypatch):
    _configure(app)

    class BadCredentialsSMTP(FakeSMTP):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.auth_response = 535

    monkeypatch.setattr(email_service.smtplib, "SMTP", BadCredentialsSMTP)

    result = email_service.send_email("student@example.com", "Reset", "Body")

    assert result.ok is False
    assert result.mode == "error"
    assert "535" in result.detail
    assert "Gmail" in result.detail


def test_auth_failure_is_not_retried(app, monkeypatch):
    _configure(app, MAIL_MAX_ATTEMPTS=3)

    class BadCredentialsSMTP(FakeSMTP):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.auth_response = 535

    monkeypatch.setattr(email_service.smtplib, "SMTP", BadCredentialsSMTP)

    result = email_service.send_email("student@example.com", "Reset", "Body")

    assert result.ok is False
    assert len(FakeSMTP.instances) == 1


def test_transient_disconnect_is_retried_once(app, monkeypatch):
    _configure(app, MAIL_MAX_ATTEMPTS=2)
    monkeypatch.setattr(email_service.time, "sleep", lambda _seconds: None)

    class FlakySMTP(FakeSMTP):
        sends = 0

        def send_message(self, message):
            type(self).sends += 1
            if type(self).sends == 1:
                raise email_service.smtplib.SMTPServerDisconnected("temporary")
            super().send_message(message)

    monkeypatch.setattr(email_service.smtplib, "SMTP", FlakySMTP)

    result = email_service.send_email("student@example.com", "Reset", "Body")

    assert result.ok is True
    assert len(FakeSMTP.instances) == 2


def test_blank_password_with_username_fails_clearly(app):
    _configure(app, MAIL_PASSWORD="")

    result = email_service.send_email("student@example.com", "Reset", "Body")

    assert result.ok is False
    assert "MAIL_PASSWORD is blank" in result.detail


def test_password_reset_renders_text_and_html(app, monkeypatch):
    captured = {}

    def fake_send(recipient, subject, text_body, html_body=None):
        captured.update(
            recipient=recipient,
            subject=subject,
            text_body=text_body,
            html_body=html_body,
        )
        return EmailResult(True, "smtp")

    monkeypatch.setattr(email_service, "send_email", fake_send)
    user = User(
        full_name="Mona Student",
        email="mona@example.com",
        password_hash="not-used",
    )

    result = email_service.send_password_reset(
        user, "https://studyhub.example.com/auth/reset-password/token"
    )

    assert result.ok is True
    assert captured["recipient"] == "mona@example.com"
    assert captured["subject"] == "Reset your StudyHub password"
    assert "Mona" in captured["text_body"]
    assert "https://studyhub.example.com/auth/reset-password/token" in captured[
        "text_body"
    ]
    assert "Choose a new password" in captured["html_body"]
    assert "https://studyhub.example.com/auth/reset-password/token" in captured[
        "html_body"
    ]


def test_password_reset_handles_blank_name(app, monkeypatch):
    captured = {}
    monkeypatch.setattr(
        email_service,
        "send_email",
        lambda recipient, subject, text_body, html_body=None: captured.update(
            text_body=text_body
        )
        or EmailResult(True, "smtp"),
    )
    user = User(full_name="   ", email="blank@example.com", password_hash="x")

    email_service.send_password_reset(user, "https://example.com/reset")

    assert "Hi there," in captured["text_body"]


def test_check_mail_reports_blank_server(app):
    app.config["MAIL_SERVER"] = ""

    result = email_service.verify_connection()

    assert result.ok is False
    assert result.mode == "console"
    assert "console mode" in result.detail


def test_check_mail_reports_success(app, monkeypatch):
    _configure(app)
    monkeypatch.setattr(email_service.smtplib, "SMTP", FakeSMTP)

    result = email_service.verify_connection()

    assert result.ok is True
    assert "succeeded" in result.detail


def test_send_test_email_command_requires_a_server(app):
    app.config["MAIL_SERVER"] = ""
    result = app.test_cli_runner().invoke(
        args=["send-test-email", "student@example.com"]
    )
    assert result.exit_code == 1
    assert "console mode" in result.output


def test_send_test_email_command_reports_success(app, monkeypatch):
    app.config["MAIL_SERVER"] = "smtp.example.com"
    monkeypatch.setattr(
        email_service,
        "send_test_message",
        lambda recipient: EmailResult(
            True, "smtp", f"Accepted by smtp.example.com for {recipient}."
        ),
    )

    result = app.test_cli_runner().invoke(
        args=["send-test-email", "student@example.com"]
    )
    assert result.exit_code == 0
    assert "Accepted by smtp.example.com" in result.output


def test_check_mail_command_reports_failure(app, monkeypatch):
    app.config["MAIL_SERVER"] = "smtp.example.com"
    monkeypatch.setattr(
        email_service,
        "verify_connection",
        lambda: EmailResult(False, "error", "Authentication failed (535): bad"),
    )

    result = app.test_cli_runner().invoke(args=["check-mail"])
    assert result.exit_code == 1
    assert "535" in result.output
