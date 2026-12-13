"""Daily email reminders for tasks that fall due soon.

The job is meant to run once a day (systemd timer or cron) and is exposed as
``flask --app app notify-due-tasks``. It:

1. Finds unfinished tasks whose ``due_date`` equals the target date, which
   defaults to *tomorrow* in ``APP_TIMEZONE``.
2. Groups them by student and sends one digest email per student, so a busy
   student receives a single message instead of one per task.
3. Records every attempt in ``task_reminders``. A ``(task_id, due_date)`` pair
   counts as delivered once the relay accepts the message, so re-running the
   job does not spam students. Failures are kept but are retried on the next
   run.

Completed tasks are never included, and changing a task's due date produces a
fresh reminder for the new date.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta

from flask import current_app
from sqlalchemy import delete, select
from sqlalchemy.orm import joinedload

from app.constants import (
    REMINDER_CONSOLE,
    REMINDER_DONE_STATUSES,
    REMINDER_FAILED,
    REMINDER_SENT,
    STATUS_COMPLETED,
)
from app.extensions import db
from app.models import Task, TaskReminder
from app.services import email_service
from app.services.timeutil import local_today


@dataclass
class ReminderSummary:
    """Outcome of one reminder run, used by the CLI and the tests."""

    target_date: date
    students: int = 0
    tasks: int = 0
    sent: int = 0
    console: int = 0
    failed: int = 0
    skipped: int = 0
    dry_run: bool = False
    failures: list[str] = field(default_factory=list)

    @property
    def delivered(self) -> int:
        return self.sent + self.console


def resolve_target_date(
    target_date: date | None = None, days_ahead: int | None = None
) -> date:
    """Pick the due date to remind about.

    ``target_date`` wins when the caller passes an explicit date; otherwise the
    configured look-ahead (default 1, i.e. tomorrow) is added to today's date
    in the application timezone.
    """
    if target_date is not None:
        return target_date
    if days_ahead is None:
        days_ahead = int(current_app.config.get("REMINDER_DAYS_AHEAD", 1))
    if days_ahead < 0:
        raise ValueError("days_ahead cannot be negative")
    return local_today() + timedelta(days=days_ahead)


def due_tasks_for(target_date: date) -> list[Task]:
    """Unfinished tasks due on ``target_date``, with course and user loaded."""
    statement = (
        select(Task)
        .options(joinedload(Task.user), joinedload(Task.course))
        .where(
            Task.due_date == target_date,
            Task.status != STATUS_COMPLETED,
        )
        .order_by(Task.user_id, Task.id)
    )
    return list(db.session.scalars(statement).unique())


def _already_reminded(task_ids: list[int], target_date: date) -> set[int]:
    if not task_ids:
        return set()
    rows = db.session.scalars(
        select(TaskReminder.task_id).where(
            TaskReminder.task_id.in_(task_ids),
            TaskReminder.due_date == target_date,
            TaskReminder.status.in_(REMINDER_DONE_STATUSES),
        )
    )
    return set(rows)


def _clear_pending_rows(task_ids: list[int], target_date: date) -> None:
    """Remove stale failure rows before retrying (keeps the unique pair free)."""
    if not task_ids:
        return
    db.session.execute(
        delete(TaskReminder).where(
            TaskReminder.task_id.in_(task_ids),
            TaskReminder.due_date == target_date,
        )
    )
    db.session.commit()


def send_due_task_reminders(
    *,
    target_date: date | None = None,
    days_ahead: int | None = None,
    dry_run: bool = False,
    force: bool = False,
) -> ReminderSummary:
    """Email each student the tasks that fall due on the target date.

    ``dry_run`` reports what would happen without sending or writing rows.
    ``force`` ignores earlier deliveries and sends again, which is useful when
    testing against a real inbox.
    """
    date_to_use = resolve_target_date(target_date, days_ahead)
    summary = ReminderSummary(target_date=date_to_use, dry_run=dry_run)

    tasks = due_tasks_for(date_to_use)
    if not tasks:
        return summary

    task_ids = [task.id for task in tasks]
    done = set() if force else _already_reminded(task_ids, date_to_use)
    pending = [task for task in tasks if task.id not in done]
    summary.skipped = len(tasks) - len(pending)
    if not pending:
        return summary

    if dry_run:
        by_user: dict[int, list[Task]] = defaultdict(list)
        for task in pending:
            by_user[task.user_id].append(task)
        summary.students = len(by_user)
        summary.tasks = len(pending)
        return summary

    # Only failure rows can still exist for these tasks, so clearing them is
    # safe and avoids a unique-constraint clash when we insert the new attempt.
    _clear_pending_rows([task.id for task in pending], date_to_use)

    by_user = defaultdict(list)
    for task in pending:
        by_user[task.user_id].append(task)

    for user_tasks in by_user.values():
        user = user_tasks[0].user
        recipient = (getattr(user, "email", "") or "").strip()
        summary.students += 1
        summary.tasks += len(user_tasks)

        if not recipient:
            result = email_service.EmailResult(
                False, "error", "The student has no email address."
            )
        else:
            try:
                result = email_service.send_task_reminder(
                    user, user_tasks, date_to_use
                )
            except Exception as exc:  # noqa: BLE001 - one bad user must not abort
                current_app.logger.exception(
                    "Reminder email crashed for user %s", user.id
                )
                result = email_service.EmailResult(
                    False, "error", f"{type(exc).__name__}: {exc}"
                )

        if result.ok:
            if result.mode == "console":
                status = REMINDER_CONSOLE
                summary.console += 1
            else:
                status = REMINDER_SENT
                summary.sent += 1
        else:
            status = REMINDER_FAILED
            summary.failed += 1
            summary.failures.append(f"{recipient or 'no address'}: {result.detail}")

        for task in user_tasks:
            db.session.add(
                TaskReminder(
                    task_id=task.id,
                    user_id=user.id,
                    due_date=date_to_use,
                    email=recipient or "unknown",
                    status=status,
                    detail=(result.detail or "")[:2000],
                )
            )
        db.session.commit()

    current_app.logger.info(
        "Reminder run for %s: %d student(s), %d task(s), %d delivered, "
        "%d failed, %d already reminded",
        date_to_use,
        summary.students,
        summary.tasks,
        summary.delivered,
        summary.failed,
        summary.skipped,
    )
    return summary
