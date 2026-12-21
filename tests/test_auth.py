from __future__ import annotations

from sqlalchemy import select
from werkzeug.security import check_password_hash

from app.extensions import db
from app.models import User
from tests.conftest import login_user, register_user


def test_registration_hashes_password(client):
    response = register_user(client)
    assert response.status_code == 200

    user = db.session.scalar(select(User))
    assert user is not None
    assert user.email == "student@example.com"
    assert user.password_hash != "password123"
    assert check_password_hash(user.password_hash, "password123")


def test_get_on_post_only_route_returns_branded_405(client):
    response = client.get("/auth/logout")
    assert response.status_code == 405
    assert b"Method not allowed" in response.data
    assert b"That action needs a button" in response.data
    assert b"405" in response.data


def test_registration_rejects_duplicate_email_case_insensitive(client):
    register_user(client)
    client.post("/auth/logout")
    response = register_user(client, email="STUDENT@example.com")
    assert b"already exists" in response.data
    assert db.session.scalar(select(db.func.count(User.id))) == 1


def test_registration_rejects_weak_password(client):
    response = client.post(
        "/auth/register",
        data={
            "full_name": "Test Student",
            "email": "student@example.com",
            "password": "short",
            "confirm_password": "short",
        },
    )
    assert b"at least 8 characters" in response.data


def test_login_wrong_password_then_success_and_logout(client):
    register_user(client)
    client.post("/auth/logout")

    bad = login_user(client, password="wrongpassword1")
    assert b"Invalid email or password" in bad.data

    good = login_user(client)
    assert b"Dashboard" in good.data

    logout = client.post("/auth/logout", follow_redirects=True)
    assert b"logged out" in logout.data
    protected = client.get("/", follow_redirects=False)
    assert protected.status_code == 302
    assert "/auth/login" in protected.headers["Location"]


def test_protected_pages_redirect_anonymous_users(client):
    for path in ("/", "/courses/", "/tasks/", "/materials/", "/calendar", "/profile"):
        response = client.get(path)
        assert response.status_code == 302
        assert "/auth/login" in response.headers["Location"]
