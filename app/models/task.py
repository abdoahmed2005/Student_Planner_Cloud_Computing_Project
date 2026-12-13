from __future__ import annotations

from app.constants import STATUS_COMPLETED
from app.extensions import db
from app.models.user import utcnow
from app.services.timeutil import local_today


class Task(db.Model):
    __tablename__ = "tasks"
    __table_args__ = (
        db.CheckConstraint(
            "priority IN ('Low', 'Medium', 'High')", name="ck_tasks_priority"
        ),
        db.CheckConstraint(
            "status IN ('Pending', 'In Progress', 'Completed')",
            name="ck_tasks_status",
        ),
        db.Index("ix_tasks_user_due_date", "user_id", "due_date"),
        db.Index("ix_tasks_user_status", "user_id", "status"),
        db.Index("ix_tasks_course_id", "course_id"),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    course_id = db.Column(
        db.Integer,
        db.ForeignKey("courses.id", ondelete="CASCADE"),
        nullable=False,
    )
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, nullable=True)
    due_date = db.Column(db.Date, nullable=False)
    priority = db.Column(db.String(10), nullable=False, default="Medium")
    status = db.Column(db.String(20), nullable=False, default="Pending")
    created_at = db.Column(
        db.DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=utcnow,
        onupdate=utcnow,
    )

    user = db.relationship("User", back_populates="tasks")
    course = db.relationship("Course", back_populates="tasks", lazy="joined")

    @property
    def is_overdue(self) -> bool:
        return self.status != STATUS_COMPLETED and self.due_date < local_today()

    def __repr__(self) -> str:
        return f"<Task {self.title!r}>"
