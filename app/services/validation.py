"""Reusable validation helpers for forms and uploads."""

from __future__ import annotations

import os
import re
from datetime import date
from urllib.parse import urljoin, urlparse

from flask import request
from werkzeug.utils import secure_filename

from app.constants import ALLOWED_EXTENSIONS

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def clean(value: str | None) -> str:
    return (value or "").strip()


def validate_email(email: str) -> str | None:
    if not email:
        return "Email address is required."
    if len(email) > 255:
        return "Email address is too long."
    if not EMAIL_RE.match(email):
        return "Enter a valid email address."
    return None


def validate_password(password: str) -> str | None:
    if not password:
        return "Password is required."
    if len(password) < 8:
        return "Password must be at least 8 characters long."
    if not re.search(r"[A-Za-z]", password) or not re.search(r"\d", password):
        return "Password must contain at least one letter and one number."
    return None


def parse_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value.strip())
    except (TypeError, ValueError):
        return None


def file_extension(filename: str) -> str:
    return os.path.splitext(filename or "")[1].lower()


def is_allowed_extension(filename: str) -> bool:
    return file_extension(filename) in ALLOWED_EXTENSIONS


def safe_filename(filename: str) -> str:
    cleaned = secure_filename(filename or "")
    return cleaned or "material"


def is_safe_redirect(target: str | None) -> bool:
    """Only allow redirects that stay on this application's host."""
    if not target:
        return False
    reference = urlparse(request.host_url)
    candidate = urlparse(urljoin(request.host_url, target))
    return (
        candidate.scheme in {"http", "https"}
        and reference.netloc == candidate.netloc
    )
