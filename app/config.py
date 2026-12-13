"""Application configuration driven entirely by environment variables."""

from __future__ import annotations

import os
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
# Some launchers (IDE run configurations, agent harnesses) export .env into the
# process environment before the app starts. That would freeze the values and
# make later edits to .env invisible. In debug mode the file is authoritative;
# in production real environment variables keep precedence.
_DEBUG_ENV = (os.environ.get("FLASK_DEBUG") or "").strip().lower() in {
    "1",
    "true",
    "yes",
    "on",
}
load_dotenv(BASE_DIR / ".env", override=_DEBUG_ENV)


def _as_bool(name: str, default: bool = False) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _database_url() -> str:
    """Normalise common PostgreSQL URL forms to the psycopg 3 driver."""
    url = (os.environ.get("DATABASE_URL") or "").strip()
    if url.startswith("postgres://"):
        return "postgresql+psycopg://" + url[len("postgres://") :]
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url[len("postgresql://") :]
    return url


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, str(default)))
    except (TypeError, ValueError):
        return default


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY", "")
    SQLALCHEMY_DATABASE_URI = _database_url()
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True}

    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = _as_bool("SESSION_COOKIE_SECURE", False)
    REMEMBER_COOKIE_HTTPONLY = True
    PERMANENT_SESSION_LIFETIME = timedelta(days=7)

    # Deployment hardening
    # Trust X-Forwarded-* only when a reverse proxy (Nginx/ALB) is in front.
    # Enabling this without a proxy lets clients spoof their IP/scheme.
    TRUST_PROXY_HEADERS = _as_bool("TRUST_PROXY_HEADERS", False)
    ENABLE_HSTS = _as_bool("ENABLE_HSTS", False)
    APP_TIMEZONE = (
        os.environ.get("APP_TIMEZONE", "UTC").strip() or "UTC"
    )

    # Rate limiting. Memory storage is per worker; set a shared Redis URI when
    # running more than one app instance.
    RATELIMIT_ENABLED = _as_bool("RATELIMIT_ENABLED", True)
    RATELIMIT_STORAGE_URI = (
        os.environ.get("RATELIMIT_STORAGE_URI", "memory://").strip()
        or "memory://"
    )
    RATELIMIT_HEADERS_ENABLED = True
    RATELIMIT_LOGIN = (
        os.environ.get("RATELIMIT_LOGIN", "10 per minute").strip()
        or "10 per minute"
    )
    RATELIMIT_FORGOT = (
        os.environ.get("RATELIMIT_FORGOT", "5 per hour").strip()
        or "5 per hour"
    )

    MAX_UPLOAD_MB = _int_env("MAX_UPLOAD_MB", 25)
    MAX_CONTENT_LENGTH = MAX_UPLOAD_MB * 1024 * 1024

    # Automatic deadline reminders. The daily job emails students whose
    # unfinished tasks fall due this many days from today, in APP_TIMEZONE.
    # 1 means "due tomorrow".
    REMINDER_DAYS_AHEAD = max(0, _int_env("REMINDER_DAYS_AHEAD", 1))

    # Password policy
    PASSWORD_MAX_AGE_DAYS = _int_env("PASSWORD_MAX_AGE_DAYS", 90)
    PASSWORD_RESET_MAX_AGE = _int_env("PASSWORD_RESET_MAX_AGE", 3600)

    # Email delivery for password resets. When MAIL_SERVER is empty the app
    # writes the full message to the server log ("console mode").
    MAIL_SERVER = os.environ.get("MAIL_SERVER", "").strip()
    MAIL_PORT = _int_env("MAIL_PORT", 587)
    MAIL_USERNAME = os.environ.get("MAIL_USERNAME", "").strip()
    MAIL_PASSWORD = os.environ.get("MAIL_PASSWORD", "")
    MAIL_USE_TLS = _as_bool("MAIL_USE_TLS", True)
    MAIL_USE_SSL = _as_bool("MAIL_USE_SSL", False)
    MAIL_TIMEOUT = _int_env("MAIL_TIMEOUT", 15)
    MAIL_MAX_ATTEMPTS = _int_env("MAIL_MAX_ATTEMPTS", 2)
    MAIL_DEFAULT_SENDER = (
        os.environ.get("MAIL_DEFAULT_SENDER", "StudyHub <no-reply@studyhub.local>").strip()
        or "StudyHub <no-reply@studyhub.local>"
    )
    APP_BASE_URL = os.environ.get("APP_BASE_URL", "").strip()

    # Social sign-in (OAuth / OpenID Connect). Leave client IDs blank to hide
    # a provider from the UI. Redirect URIs:
    #   <APP_BASE_URL>/auth/oauth/google/callback
    #   <APP_BASE_URL>/auth/oauth/microsoft/callback
    GOOGLE_CLIENT_ID = os.environ.get("GOOGLE_CLIENT_ID", "").strip()
    GOOGLE_CLIENT_SECRET = os.environ.get("GOOGLE_CLIENT_SECRET", "").strip()
    MICROSOFT_CLIENT_ID = os.environ.get("MICROSOFT_CLIENT_ID", "").strip()
    MICROSOFT_CLIENT_SECRET = os.environ.get("MICROSOFT_CLIENT_SECRET", "").strip()
    MICROSOFT_TENANT = (
        os.environ.get("MICROSOFT_TENANT", "common").strip() or "common"
    )

    S3_BUCKET_NAME = os.environ.get("S3_BUCKET_NAME", "").strip()
    AWS_REGION = os.environ.get("AWS_REGION", "us-east-1").strip() or "us-east-1"
    S3_PRESIGN_EXPIRY = _int_env("S3_PRESIGN_EXPIRY", 300)

    WTF_CSRF_TIME_LIMIT = None
