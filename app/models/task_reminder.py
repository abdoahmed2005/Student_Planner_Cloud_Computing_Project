from __future__ import annotations

from app.extensions import db
from app.models.user import utcnow


class TaskReminder(db.Model):
    """A record of one deadline reminder for a task.

    The row is written after the email is handed to the mail server (or printed
    in console mode). The unique pair ``(task_id, due_date)`` guarantees that a
    task is reminded about most once per due date, even if the daily job runs
    twice. If the due date later changes, the new date gets its own reminder.
    Failed deliveries are stored too, but they do not count as delivered, so the
    next run retries them.
    """

    __tablename__ = "task_reminders"
    __table_args__ = (
        db.UniqueConstraint(
            "task_id", "due_date", name="uq_task_reminders_task_due"
        ),
        db.Index("ix_task_reminders_user_id", "user_id"),
    )

    id = db.Column(db.Integer, primary_key=True)
    task_id = db.Column(
        db.Integer,
        db.ForeignKey("tasks.id", ondelete="CASCADE"),
        nullable=False,
    )
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    due_date = db.Column(db.Date, nullable=False)
    email = db.Column(db.String(255), nullable=False)
    status = db.Column(db.String(20), nullable=False)
    detail = db.Column(db.Text, nullable=True)
    created_at = db.Column(
        db.DateTime(timezone=True), nullable=False, default=utcnow
    )

    task = db.relationship("Task")

    def __repr__(self) -> str:
        return f"<TaskReminder task={self.task_id} due={self.due_date}>"
