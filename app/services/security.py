"""Password policy and reset-token helpers.

The reset token is signed with the application SECRET_KEY and carries a
fingerprint of the current password hash. Changing or resetting the password
therefore invalidates every token that was issued before the change.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone

from flask import current_app
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from app.extensions import db
from app.models import User

RESET_SALT = "studyhub-password-reset-v1"


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def password_stamp(user: User) -> str:
    """Short fingerprint of the password hash.

    Stored in the session and in reset tokens so that a password change both
    signs other sessions out and makes old reset links unusable.
    """
    source = user.password_hash or f"oauth:{user.auth_provider}:{user.id}"
    digest = hashlib.sha256(source.encode("utf-8")).hexdigest()
    return digest[:20]


def password_changed_at(user: User) -> datetime:
    value = user.password_changed_at or user.created_at or utcnow()
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value


def password_expires_at(user: User) -> datetime:
    max_age = int(current_app.config.get("PASSWORD_MAX_AGE_DAYS", 90))
    return password_changed_at(user) + timedelta(days=max_age)


def password_age_days(user: User) -> int:
    age = utcnow() - password_changed_at(user)
    return max(0, age.days)


def password_expired(user: User) -> bool:
    # OAuth-only accounts have no local password to rotate.
    if not user.password_hash:
        return False
    return utcnow() >= password_expires_at(user)


def _serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(
        current_app.config["SECRET_KEY"], salt=RESET_SALT
    )


def generate_reset_token(user: User) -> str:
    return _serializer().dumps({"uid": user.id, "stamp": password_stamp(user)})


def load_reset_token(token: str) -> User | None:
    max_age = int(current_app.config.get("PASSWORD_RESET_MAX_AGE", 3600))
    try:
        payload = _serializer().loads(token, max_age=max_age)
    except (BadSignature, SignatureExpired):
        return None
    if not isinstance(payload, dict):
        return None
    try:
        user_id = int(payload.get("uid"))
    except (TypeError, ValueError):
        return None
    user = db.session.get(User, user_id)
    if user is None:
        return None
    if payload.get("stamp") != password_stamp(user):
        return None
    return user
