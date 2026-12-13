from __future__ import annotations

from app.extensions import db
from app.models.user import utcnow


class Course(db.Model):
    __tablename__ = "courses"
    __table_args__ = (
        db.UniqueConstraint(
            "user_id", "course_code", name="uq_courses_user_course_code"
        ),
        db.Index("ix_courses_user_id", "user_id"),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    course_name = db.Column(db.String(150), nullable=False)
    course_code = db.Column(db.String(20), nullable=False)
    description = db.Column(db.Text, nullable=True)
    instructor = db.Column(db.String(120), nullable=True)
    semester = db.Column(db.String(50), nullable=True)
    created_at = db.Column(
        db.DateTime(timezone=True), nullable=False, default=utcnow
    )

    user = db.relationship("User", back_populates="courses")
    tasks = db.relationship(
        "Task",
        back_populates="course",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="Task.due_date",
    )
    materials = db.relationship(
        "StudyMaterial",
        back_populates="course",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="StudyMaterial.uploaded_at.desc()",
    )

    def __repr__(self) -> str:
        return f"<Course {self.course_code}>"
