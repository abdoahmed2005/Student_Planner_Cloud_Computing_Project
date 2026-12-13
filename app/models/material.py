from __future__ import annotations

from app.extensions import db
from app.models.user import utcnow


class StudyMaterial(db.Model):
    __tablename__ = "study_materials"
    __table_args__ = (
        db.CheckConstraint("file_size > 0", name="ck_materials_file_size"),
        db.Index("ix_study_materials_user_id", "user_id"),
        db.Index("ix_study_materials_course_id", "course_id"),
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
    original_filename = db.Column(db.String(255), nullable=False)
    s3_key = db.Column(db.String(512), nullable=False, unique=True)
    file_type = db.Column(db.String(100), nullable=False)
    file_size = db.Column(db.BigInteger, nullable=False)
    uploaded_at = db.Column(
        db.DateTime(timezone=True), nullable=False, default=utcnow
    )

    user = db.relationship("User", back_populates="materials")
    course = db.relationship(
        "Course", back_populates="materials", lazy="joined"
    )

    def __repr__(self) -> str:
        return f"<StudyMaterial {self.title!r}>"
