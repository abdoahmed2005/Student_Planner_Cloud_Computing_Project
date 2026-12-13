"""Email delivery for StudyHub password resets and diagnostics.

The service speaks SMTP directly, so it works with Gmail, Google Workspace,
Amazon SES, Brevo, SendGrid, and any other relay without extra dependencies.

Design points:

- ``MAIL_SERVER`` blank  -> console mode: the full message (including the reset
  link) is written to the application log, which keeps local development
  usable.
- STARTTLS (usually port 587) or implicit TLS / SMTPS (usually port 465).
- Multipart messages: a plain-text body plus an optional HTML version.
- AUTH PLAIN/LOGIN is issued explicitly. ``smtplib.login`` retries several
  mechanisms and can hide a rejected credential behind a generic disconnect;
  doing one explicit exchange surfaces the real ``535 BadCredentials`` reply.
- One retry on transient connection failures. Authentication errors are final
  because retrying a wrong password only makes the provider throttle harder.
"""

from __future__ import annotations

import base64
import smtplib
import ssl
import time
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formatdate, make_msgid, parseaddr

from flask import current_app, render_template

from app.services.timeutil import local_today


@dataclass(frozen=True)
class EmailResult:
    """Outcome of an email operation.

    ``mode`` is ``smtp`` for a real hand-off, ``console`` when the message was
    written to the log, and ``error`` when delivery failed.
    """

    ok: bool
    mode: str
    detail: str = ""

    def __bool__(self) -> bool:  # lets callers use ``if result:``
        return self.ok


def is_configured() -> bool:
    """True when a real SMTP relay is configured."""
    return bool((current_app.config.get("MAIL_SERVER") or "").strip())


def _normalise_password(value: str | None) -> str:
    """Gmail shows App Passwords as four groups of four letters.

    SMTP expects the 16 characters without the display spaces. Non-breaking
    spaces appear when a password is copied from some browsers.
    """
    return (value or "").replace(" ", "").replace("\u00a0", "")


def _sender() -> str:
    return (
        current_app.config.get("MAIL_DEFAULT_SENDER")
        or "StudyHub <no-reply@studyhub.local>"
    ).strip()


def _sender_domain() -> str:
    _, address = parseaddr(_sender())
    domain = address.rpartition("@")[2]
    return domain or "studyhub.local"


def _build_message(
    recipient: str,
    subject: str,
    text_body: str,
    html_body: str | None,
) -> EmailMessage:
    message = EmailMessage()
    message["From"] = _sender()
    message["To"] = recipient
    message["Subject"] = subject
    message["Date"] = formatdate(localtime=True)
    message["Message-ID"] = make_msgid(domain=_sender_domain())
    message.set_content(text_body)
    if html_body:
        message.add_alternative(html_body, subtype="html")
    return message


def _connect(server: str, port: int, timeout: int) -> smtplib.SMTP:
    use_ssl = bool(current_app.config.get("MAIL_USE_SSL", False))
    use_tls = bool(current_app.config.get("MAIL_USE_TLS", True))

    if use_ssl and use_tls:
        current_app.logger.warning(
            "MAIL_USE_SSL and MAIL_USE_TLS are both enabled; using implicit TLS "
            "and ignoring STARTTLS."
        )

    context = ssl.create_default_context()
    if use_ssl:
        smtp = smtplib.SMTP_SSL(server, port, timeout=timeout, context=context)
        smtp.ehlo()
        return smtp

    smtp = smtplib.SMTP(server, port, timeout=timeout)
    smtp.ehlo()
    if use_tls:
        smtp.starttls(context=context)
        smtp.ehlo()
    return smtp


def _authenticate(smtp: smtplib.SMTP, username: str, password: str) -> None:
    """Authenticate with a single, explicit mechanism.

    Raises ``smtplib.SMTPAuthenticationError`` with the provider's actual reply
    instead of letting ``smtplib.login`` mask it as a disconnect.
    """
    mechanisms = (smtp.esmtp_features.get("auth") or "").upper().split()

    if "PLAIN" in mechanisms:
        token = base64.b64encode(
            f"\0{username}\0{password}".encode("utf-8")
        ).decode("ascii")
        code, response = smtp.docmd("AUTH", f"PLAIN {token}")
        if code == 235:
            return
        raise smtplib.SMTPAuthenticationError(code, response)

    if "LOGIN" in mechanisms:
        code, response = smtp.docmd("AUTH", "LOGIN")
        if code != 334:
            raise smtplib.SMTPAuthenticationError(code, response)
        code, response = smtp.docmd(
            base64.b64encode(username.encode("utf-8")).decode("ascii")
        )
        if code != 334:
            raise smtplib.SMTPAuthenticationError(code, response)
        code, response = smtp.docmd(
            base64.b64encode(password.encode("utf-8")).decode("ascii")
        )
        if code == 235:
            return
        raise smtplib.SMTPAuthenticationError(code, response)

    # Unusual relay: fall back to the standard negotiation.
    smtp.login(username, password)


def _auth_error_detail(exc: smtplib.SMTPAuthenticationError) -> str:
    response = exc.smtp_error
    if isinstance(response, bytes):
        response = response.decode("utf-8", "replace")
    response = " ".join(str(response).split())
    detail = f"Authentication failed ({exc.smtp_code}): {response}"
    if exc.smtp_code == 535:
        detail += (
            " For Gmail, confirm MAIL_USERNAME is the account that owns the App "
            "Password, copy the 16-character password with the copy button, and "
            "remember that deleting an App Password revokes it immediately."
        )
    return detail


def _close(smtp: smtplib.SMTP | None) -> None:
    if smtp is None:
        return
    try:
        smtp.quit()
    except Exception:
        try:
            smtp.close()
        except Exception:
            pass


def _smtp_settings() -> tuple[str, int, int, int]:
    config = current_app.config
    server = (config.get("MAIL_SERVER") or "").strip()
    port = int(config.get("MAIL_PORT", 587))
    timeout = int(config.get("MAIL_TIMEOUT", 15))
    attempts = max(1, int(config.get("MAIL_MAX_ATTEMPTS", 2)))
    return server, port, timeout, attempts


def send_email(
    recipient: str,
    subject: str,
    text_body: str,
    html_body: str | None = None,
) -> EmailResult:
    """Deliver one message, or print it to the log when unconfigured."""
    server, port, timeout, attempts = _smtp_settings()

    if not server:
        current_app.logger.warning(
            "\n===== StudyHub email (console mode) =====\n"
            "To: %s\nSubject: %s\n\n%s\n"
            "Set MAIL_SERVER and the other MAIL_* values in .env to deliver "
            "email for real.\n"
            "=========================================\n",
            recipient,
            subject,
            text_body,
        )
        return EmailResult(
            True,
            "console",
            f"MAIL_SERVER is blank: printed the message for {recipient} to the "
            "application log.",
        )

    message = _build_message(recipient, subject, text_body, html_body)
    username = (current_app.config.get("MAIL_USERNAME") or "").strip()
    password = _normalise_password(current_app.config.get("MAIL_PASSWORD"))

    if username and not password:
        return EmailResult(
            False,
            "error",
            "MAIL_USERNAME is set but MAIL_PASSWORD is blank.",
        )

    last_error = "SMTP delivery failed."
    for attempt in range(1, attempts + 1):
        smtp: smtplib.SMTP | None = None
        try:
            smtp = _connect(server, port, timeout)
            if username:
                _authenticate(smtp, username, password)
            smtp.send_message(message)
            current_app.logger.info(
                "Email accepted by %s:%s for %s", server, port, recipient
            )
            return EmailResult(
                True, "smtp", f"Accepted by {server}:{port} for {recipient}."
            )
        except smtplib.SMTPAuthenticationError as exc:
            last_error = _auth_error_detail(exc)
            current_app.logger.error(
                "Email authentication failed for %s: %s", recipient, last_error
            )
            return EmailResult(False, "error", last_error)
        except (
            smtplib.SMTPServerDisconnected,
            smtplib.SMTPConnectError,
            TimeoutError,
            OSError,
        ) as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            current_app.logger.warning(
                "Email attempt %d/%d to %s:%s failed: %s",
                attempt,
                attempts,
                server,
                port,
                last_error,
            )
            if attempt < attempts:
                time.sleep(min(2.0, 0.5 * attempt))
                continue
        except smtplib.SMTPException as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            current_app.logger.exception(
                "Email delivery failed for %s via %s:%s", recipient, server, port
            )
            break
        finally:
            _close(smtp)

    current_app.logger.error(
        "Could not deliver email to %s via %s:%s: %s",
        recipient,
        server,
        port,
        last_error,
    )
    return EmailResult(False, "error", last_error)


def send_password_reset(user, reset_url: str) -> EmailResult:
    """Render and send the password-reset email (text + HTML)."""
    name = (user.full_name or "").strip()
    first_name = name.split()[0] if name else "there"
    expiry_minutes = max(
        1, int(current_app.config.get("PASSWORD_RESET_MAX_AGE", 3600)) // 60
    )
    context = {
        "first_name": first_name or "there",
        "reset_url": reset_url,
        "expiry_minutes": expiry_minutes,
    }
    text_body = render_template("email/password_reset.txt", **context)
    html_body = render_template("email/password_reset.html", **context)
    return send_email(
        user.email,
        "Reset your StudyHub password",
        text_body,
        html_body,
    )


def _tasks_url() -> str:
    """Absolute link to the task list, or a relative one during local dev."""
    base = (current_app.config.get("APP_BASE_URL") or "").strip().rstrip("/")
    return f"{base}/tasks/" if base else "/tasks/"


_PRIORITY_ORDER = {"High": 0, "Medium": 1, "Low": 2}


def send_task_reminder(user, tasks, due_date) -> EmailResult:
    """Send one digest listing the student's tasks that fall due on a date.

    A single email per student keeps the message useful and stays well inside
    Gmail's daily sending limits.
    """
    name = (user.full_name or "").strip()
    first_name = name.split()[0] if name else "there"
    count = len(tasks)
    days_ahead = (due_date - local_today()).days
    if days_ahead == 0:
        when_label = "today"
    elif days_ahead == 1:
        when_label = "tomorrow"
    else:
        when_label = f"on {due_date:%b %d}"

    ordered = sorted(
        tasks,
        key=lambda task: (
            _PRIORITY_ORDER.get(task.priority, 3),
            (task.title or "").lower(),
        ),
    )
    context = {
        "first_name": first_name or "there",
        "count": count,
        "plural": "" if count == 1 else "s",
        "due_date": due_date,
        "when_label": when_label,
        "tasks": [
            {
                "title": task.title,
                "course": task.course.course_code if task.course else "",
                "course_name": task.course.course_name if task.course else "",
                "priority": task.priority,
                "status": task.status,
            }
            for task in ordered
        ],
        "tasks_url": _tasks_url(),
    }
    text_body = render_template("email/task_reminder.txt", **context)
    html_body = render_template("email/task_reminder.html", **context)
    subject = f"{count} task{context['plural']} due {when_label} - StudyHub"
    return send_email(user.email, subject, text_body, html_body)


def send_test_message(recipient: str) -> EmailResult:
    """Send a small diagnostic message through the configured relay."""
    text_body = render_template("email/test_message.txt")
    html_body = render_template("email/test_message.html")
    return send_email(
        recipient,
        "StudyHub email delivery test",
        text_body,
        html_body,
    )


def verify_connection() -> EmailResult:
    """Authenticate to the relay without sending a message."""
    server, port, timeout, _ = _smtp_settings()
    if not server:
        return EmailResult(
            False,
            "console",
            "MAIL_SERVER is blank, so StudyHub is in console mode. Set the "
            "MAIL_* values in .env to test real delivery.",
        )

    username = (current_app.config.get("MAIL_USERNAME") or "").strip()
    password = _normalise_password(current_app.config.get("MAIL_PASSWORD"))
    if username and not password:
        return EmailResult(
            False,
            "error",
            "MAIL_USERNAME is set but MAIL_PASSWORD is blank.",
        )

    use_ssl = bool(current_app.config.get("MAIL_USE_SSL", False))
    use_tls = bool(current_app.config.get("MAIL_USE_TLS", True))
    smtp: smtplib.SMTP | None = None
    try:
        smtp = _connect(server, port, timeout)
        if username:
            _authenticate(smtp, username, password)
            detail = f"SMTP authentication succeeded for {username}."
        else:
            detail = (
                "SMTP is reachable; MAIL_USERNAME is blank, so no "
                "authentication was attempted."
            )
        return EmailResult(True, "smtp", detail)
    except smtplib.SMTPAuthenticationError as exc:
        return EmailResult(False, "error", _auth_error_detail(exc))
    except (
        smtplib.SMTPServerDisconnected,
        smtplib.SMTPConnectError,
        TimeoutError,
        OSError,
    ) as exc:
        if isinstance(exc, smtplib.SMTPServerDisconnected) and username:
            return EmailResult(
                False,
                "error",
                "The mail server closed the connection during authentication. "
                "Gmail does this after several wrong passwords: stop retrying "
                "for 15-30 minutes, confirm the App Password belongs to "
                f"{username}, then try once.",
            )
        return EmailResult(
            False,
            "error",
            f"Connection failed: {type(exc).__name__}: {exc}. Check the host, "
            "port, and TLS flags.",
        )
    except smtplib.SMTPException as exc:
        return EmailResult(
            False, "error", f"SMTP error: {type(exc).__name__}: {exc}"
        )
    finally:
        _close(smtp)
