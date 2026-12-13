from __future__ import annotations

from datetime import timedelta
from urllib.parse import urlparse

from sqlalchemy import select
from werkzeug.security import check_password_hash

from app.extensions import db
from app.models import User
from app.services import email_service
from app.services.email_service import EmailResult
from app.services.security import utcnow
from tests.conftest import login_user, register_user


def _request_reset_link(client, monkeypatch) -> str:
    captured = {}

    def fake_send(user, reset_url):
        captured["email"] = user.email
        captured["url"] = reset_url
        return EmailResult(True, "smtp")

    monkeypatch.setattr(email_service, "send_password_reset", fake_send)
    client.post(
        "/auth/forgot-password",
        data={"email": "student@example.com"},
    )
    assert "url" in captured
    return urlparse(captured["url"]).path


def test_forgot_password_sends_link_for_existing_account(client, monkeypatch):
    register_user(client)
    client.post("/auth/logout")
    captured = {}
    monkeypatch.setattr(
        email_service,
        "send_password_reset",
        lambda user, url: captured.update(email=user.email, url=url)
        or EmailResult(True, "smtp"),
    )

    response = client.post(
        "/auth/forgot-password",
        data={"email": "student@example.com"},
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert b"If that email is registered" in response.data
    assert captured["email"] == "student@example.com"
    assert "/auth/reset-password/" in captured["url"]


def test_forgot_password_does_not_reveal_unknown_accounts(client, monkeypatch):
    calls = {"count": 0}
    monkeypatch.setattr(
        email_service,
        "send_password_reset",
        lambda *args: calls.update(count=calls["count"] + 1)
        or EmailResult(True, "smtp"),
    )

    response = client.post(
        "/auth/forgot-password",
        data={"email": "nobody@example.com"},
        follow_redirects=True,
    )
    assert b"If that email is registered" in response.data
    assert calls["count"] == 0


def test_reset_link_changes_password_and_cannot_be_reused(client, monkeypatch):
    register_user(client)
    client.post("/auth/logout")
    path = _request_reset_link(client, monkeypatch)

    page = client.get(path)
    assert page.status_code == 200
    assert b"Choose a new password" in page.data

    changed = client.post(
        path,
        data={"password": "brandnew123", "confirm_password": "brandnew123"},
        follow_redirects=True,
    )
    assert b"Please log in with your new password" in changed.data

    old_login = login_user(client, password="password123")
    assert b"Invalid email or password" in old_login.data
    client.post("/auth/logout")

    new_login = login_user(client, password="brandnew123")
    assert b"Dashboard" in new_login.data

    reused = client.get(path)
    assert reused.status_code == 400
    assert b"no longer valid" in reused.data


def test_reset_link_validates_password_rules(client, monkeypatch):
    register_user(client)
    client.post("/auth/logout")
    path = _request_reset_link(client, monkeypatch)

    weak = client.post(
        path,
        data={"password": "short", "confirm_password": "short"},
    )
    assert b"at least 8 characters" in weak.data

    mismatch = client.post(
        path,
        data={"password": "validpass123", "confirm_password": "different123"},
    )
    assert b"do not match" in mismatch.data

    user = db.session.scalar(select(User))
    assert check_password_hash(user.password_hash, "password123")
    # The untouched password still authenticates.
    logged_in = login_user(client, password="password123")
    assert b"Dashboard" in logged_in.data


def test_reset_link_is_invalidated_by_a_password_change(client, monkeypatch):
    register_user(client)
    client.post("/auth/logout")
    path = _request_reset_link(client, monkeypatch)

    login_user(client)
    client.post(
        "/profile/password",
        data={
            "current_password": "password123",
            "new_password": "anotherpass123",
            "confirm_password": "anotherpass123",
        },
        follow_redirects=True,
    )

    stale = client.get(path)
    assert stale.status_code == 400


def test_expired_password_forces_a_change(auth_client):
    user = db.session.scalar(select(User))
    user.password_changed_at = utcnow() - timedelta(days=91)
    db.session.commit()

    blocked = auth_client.get("/", follow_redirects=False)
    assert blocked.status_code == 302
    assert "/auth/password-expired" in blocked.headers["Location"]

    page = auth_client.get("/auth/password-expired")
    assert page.status_code == 200
    assert b"password has expired" in page.data

    changed = auth_client.post(
        "/auth/password-expired",
        data={
            "current_password": "password123",
            "password": "rotatedpass123",
            "confirm_password": "rotatedpass123",
        },
        follow_redirects=True,
    )
    assert b"Password updated" in changed.data

    db.session.refresh(user)
    assert user.password_changed_at > utcnow() - timedelta(minutes=5)
    assert auth_client.get("/").status_code == 200


def test_unexpired_users_are_not_redirected(auth_client):
    user = db.session.scalar(select(User))
    user.password_changed_at = utcnow() - timedelta(days=89)
    db.session.commit()

    response = auth_client.get("/", follow_redirects=False)
    assert response.status_code == 200


def test_password_change_signs_out_other_sessions(app, auth_client):
    other_session = app.test_client()
    login_user(other_session)
    assert other_session.get("/").status_code == 200

    changed = auth_client.post(
        "/profile/password",
        data={
            "current_password": "password123",
            "new_password": "anotherpass123",
            "confirm_password": "anotherpass123",
        },
        follow_redirects=True,
    )
    assert b"Password changed successfully" in changed.data
    assert auth_client.get("/profile").status_code == 200

    stale = other_session.get("/", follow_redirects=False)
    assert stale.status_code == 302
    assert "/auth/login" in stale.headers["Location"]


def test_profile_shows_next_required_change(auth_client):
    response = auth_client.get("/profile")
    assert b"next change is required by" in response.data
    assert b"90-day policy" in response.data
