"""Tests for Google/Microsoft sign-in support.

Real OAuth providers cannot be called from the test suite, so these tests
cover the parts that do not need network access: provider discovery, the
graceful fallback when a provider is unconfigured, and the account resolution
logic (create, link, and identity validation).
"""

from __future__ import annotations

from app.extensions import db
from app.models import User
from app.services.oauth_service import (
    configured_providers,
    resolve_oauth_user,
)


def test_no_providers_configured(app):
    with app.app_context():
        assert configured_providers() == []


def test_login_page_always_has_google_button(client):
    page = client.get("/auth/login")
    assert page.status_code == 200
    assert b"Sign in with google" in page.data
    assert b"/auth/oauth/google" in page.data
    assert b"Continue with Google" not in page.data
    assert b"Continue with Microsoft" not in page.data


def test_login_page_does_not_duplicate_configured_google(app):
    app.config["GOOGLE_CLIENT_ID"] = "test-client-id"
    app.config["GOOGLE_CLIENT_SECRET"] = "test-client-secret"
    from app.services.oauth_service import init_oauth

    init_oauth(app)
    client = app.test_client()
    page = client.get("/auth/login")
    assert page.status_code == 200
    assert b"Sign in with google" in page.data
    assert b"Continue with Google" not in page.data
    assert b"Continue with Microsoft" not in page.data


def test_configured_microsoft_still_appears(app):
    app.config["MICROSOFT_CLIENT_ID"] = "test-client-id"
    app.config["MICROSOFT_CLIENT_SECRET"] = "test-client-secret"
    from app.services.oauth_service import init_oauth

    init_oauth(app)
    client = app.test_client()
    page = client.get("/auth/login")
    assert page.status_code == 200
    assert b"Continue with Microsoft" in page.data
    assert b"Sign in with google" in page.data


def test_unconfigured_provider_redirects_to_login(client):
    response = client.get("/auth/oauth/google")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/auth/login")


def test_unknown_provider_is_rejected(client):
    response = client.get("/auth/oauth/facebook")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/auth/login")


def test_resolve_creates_oauth_only_user(app):
    with app.app_context():
        user, error = resolve_oauth_user(
            "google",
            {"userinfo": {"email": "new@example.com", "email_verified": True, "sub": "abc123", "name": "New Student"}},
            None,
        )
        assert error is None
        assert user is not None
        assert user.email == "new@example.com"
        assert user.password_hash is None
        assert user.auth_provider == "google"
        assert user.provider_sub == "abc123"
        assert db.session.get(User, user.id) is not None


def test_resolve_links_existing_local_account(app):
    with app.app_context():
        existing = User(
            full_name="Existing Student",
            email="existing@example.com",
            password_hash="not-a-real-hash",
        )
        db.session.add(existing)
        db.session.commit()
        user_id = existing.id

        user, error = resolve_oauth_user(
            "microsoft",
            {"userinfo": {"email": "existing@example.com", "sub": "ms-1", "name": "Existing Student"}},
            None,
        )
        assert error is None
        assert user is not None
        assert user.id == user_id
        assert user.auth_provider == "microsoft"
        assert user.provider_sub == "ms-1"


def test_resolve_rejects_missing_email(app):
    with app.app_context():
        user, error = resolve_oauth_user("google", {"userinfo": {"sub": "x"}}, None)
        assert user is None
        assert "email" in (error or "").lower()


def test_resolve_rejects_unverified_email(app):
    with app.app_context():
        user, error = resolve_oauth_user(
            "google",
            {"userinfo": {"email": "unverified@example.com", "email_verified": False, "sub": "x"}},
            None,
        )
        assert user is None
        assert "verified" in (error or "").lower()
