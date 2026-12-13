"""Tests for the daily deadline reminder service.

No SMTP connection is opened: ``email_service.send_email`` is replaced with a
recorder, so the real message templates are still rendered and inspected.
"""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select

from app.constants import STATUS_COMPLETED
from app.extensions import db
from app.models import TaskReminder
from app.services import email_service
from app.services.email_service import EmailResult
from app.services.reminder_service import (
    resolve_target_date,
    send_due_task_reminders,
)
from app.services.timeutil import local_today
from tests.conftest import create_course, create_task, create_user


def _capture(monkeypatch, result_factory=None):
    """Replace send_email with a recorder and return the captured messages."""
    sent: list[dict] = []

    def fake_send(recipient, subject, text_body, html_body=None):
        sent.append(
            {
                "recipient": recipient,
                "subject": subject,
                "text": text_body,
                "html": html_body,
            }
        )
        if result_factory is not None:
            return result_factory(len(sent))
        return EmailResult(True, "smtp", "Accepted.")

    monkeypatch.setattr(email_service, "send_email", fake_send)
    return sent


def _tomorrow():
    return local_today() + timedelta(days=1)


def test_sends_one_digest_per_student_for_tomorrow(app, monkeypatch):
    sent = _capture(monkeypatch)
    with app.app_context():
        sam = create_user(email="sam@example.com", full_name="Sam Student")
        lee = create_user(email="lee@example.com", full_name="Lee Learner")
        sam_course = create_course(sam.id, code="CSE101")
        lee_course = create_course(lee.id, code="MAT201")
        due = _tomorrow()

        create_task(sam.id, sam_course.id, title="Essay", due_date=due)
        create_task(sam.id, sam_course.id, title="Lab report", due_date=due)
        create_task(lee.id, lee_course.id, title="Problem set", due_date=due)
        # Excluded: completed, and a task due later.
        create_task(
            sam.id, sam_course.id, title="Done", due_date=due, status=STATUS_COMPLETED
        )
        create_task(
            sam.id, sam_course.id, title="Next week", due_date=due + timedelta(days=6)
        )

        summary = send_due_task_reminders()

    assert summary.target_date == due
    assert summary.students == 2
    assert summary.tasks == 3
    assert summary.sent == 2
    assert summary.failed == 0
    assert summary.skipped == 0

    by_recipient = {message["recipient"]: message for message in sent}
    assert set(by_recipient) == {"sam@example.com", "lee@example.com"}

    sam_message = by_recipient["sam@example.com"]
    assert "2 tasks due tomorrow" in sam_message["subject"]
    assert "Essay" in sam_message["text"]
    assert "Lab report" in sam_message["text"]
    assert "Done" not in sam_message["text"]
    assert "Next week" not in sam_message["text"]
    assert sam_message["html"] and "Essay" in sam_message["html"]

    assert "1 task due tomorrow" in by_recipient["lee@example.com"]["subject"]


def test_second_run_does_not_resend(app, monkeypatch):
    sent = _capture(monkeypatch)
    with app.app_context():
        student = create_user(email="sam@example.com")
        course = create_course(student.id)
        create_task(student.id, course.id, title="Essay", due_date=_tomorrow())

        first = send_due_task_reminders()
        second = send_due_task_reminders()

        reminders = db.session.scalars(select(TaskReminder)).all()

    assert first.sent == 1
    assert second.sent == 0
    assert second.skipped == 1
    assert len(sent) == 1
    assert len(reminders) == 1
    assert reminders[0].status == "sent"


def test_force_resends_and_replaces_the_record(app, monkeypatch):
    sent = _capture(monkeypatch)
    with app.app_context():
        student = create_user(email="sam@example.com")
        course = create_course(student.id)
        create_task(student.id, course.id, title="Essay", due_date=_tomorrow())

        send_due_task_reminders()
        forced = send_due_task_reminders(force=True)

        reminders = db.session.scalars(select(TaskReminder)).all()

    assert forced.sent == 1
    assert len(sent) == 2
    assert len(reminders) == 1


def test_failed_delivery_is_retried_next_run(app, monkeypatch):
    sent = _capture(
        monkeypatch,
        result_factory=lambda count: (
            EmailResult(False, "error", "relay rejected")
            if count == 1
            else EmailResult(True, "smtp", "Accepted.")
        ),
    )
    with app.app_context():
        student = create_user(email="sam@example.com")
        course = create_course(student.id)
        create_task(student.id, course.id, title="Essay", due_date=_tomorrow())

        first = send_due_task_reminders()
        second = send_due_task_reminders()

        reminders = db.session.scalars(select(TaskReminder)).all()

    assert first.failed == 1
    assert first.failures and "relay rejected" in first.failures[0]
    assert second.sent == 1
    assert second.skipped == 0
    assert len(sent) == 2
    assert len(reminders) == 1
    assert reminders[0].status == "sent"


def test_console_mode_counts_as_delivered(app, monkeypatch):
    sent = _capture(
        monkeypatch,
        result_factory=lambda count: EmailResult(True, "console", "printed"),
    )
    with app.app_context():
        student = create_user(email="sam@example.com")
        course = create_course(student.id)
        create_task(student.id, course.id, title="Essay", due_date=_tomorrow())

        first = send_due_task_reminders()
        second = send_due_task_reminders()

    assert first.console == 1
    assert first.sent == 0
    assert second.skipped == 1
    assert len(sent) == 1


def test_completed_tasks_are_skipped(app, monkeypatch):
    sent = _capture(monkeypatch)
    with app.app_context():
        student = create_user(email="sam@example.com")
        course = create_course(student.id)
        create_task(
            student.id,
            course.id,
            title="Finished",
            due_date=_tomorrow(),
            status=STATUS_COMPLETED,
        )

        summary = send_due_task_reminders()

    assert summary.students == 0
    assert summary.tasks == 0
    assert sent == []


def test_resolve_target_date_defaults_to_tomorrow(app):
    with app.app_context():
        assert resolve_target_date() == local_today() + timedelta(days=1)
        assert resolve_target_date(days_ahead=0) == local_today()


def test_cli_dry_run(app):
    with app.app_context():
        student = create_user(email="sam@example.com")
        course = create_course(student.id)
        create_task(student.id, course.id, title="Essay", due_date=_tomorrow())

    runner = app.test_cli_runner()
    result = runner.invoke(args=["notify-due-tasks", "--dry-run"])

    assert result.exit_code == 0, result.output
    assert "DRY RUN" in result.output
    assert "1 student(s)" in result.output
    assert "1 task(s)" in result.output


def test_cli_rejects_an_invalid_date(app):
    runner = app.test_cli_runner()
    result = runner.invoke(args=["notify-due-tasks", "--date", "not-a-date"])

    assert result.exit_code != 0
    assert "YYYY-MM-DD" in result.output or "2026-12-11" in result.output
