from __future__ import annotations

from datetime import datetime, timezone

from flask_login import UserMixin

from app.extensions import db


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class User(UserMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    full_name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(255), nullable=False, unique=True, index=True)
    # Nullable for accounts created via Google/Microsoft sign-in.
    password_hash = db.Column(db.String(255), nullable=True)
    auth_provider = db.Column(db.String(32), nullable=True)
    provider_sub = db.Column(db.String(255), nullable=True, index=True)
    created_at = db.Column(
        db.DateTime(timezone=True), nullable=False, default=utcnow
    )
    password_changed_at = db.Column(
        db.DateTime(timezone=True), nullable=False, default=utcnow
    )

    courses = db.relationship(
        "Course",
        back_populates="user",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="selectin",
    )
    tasks = db.relationship(
        "Task",
        back_populates="user",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    materials = db.relationship(
        "StudyMaterial",
        back_populates="user",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    def __repr__(self) -> str:
        return f"<User {self.email}>"
