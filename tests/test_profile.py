from __future__ import annotations

from sqlalchemy import select

from app.extensions import db
from app.models import User
from tests.conftest import login_user


def test_update_full_name(auth_client):
    response = auth_client.post(
        "/profile",
        data={"full_name": "Updated Student"},
        follow_redirects=True,
    )
    assert b"Profile updated" in response.data
    user = db.session.scalar(select(User))
    assert user.full_name == "Updated Student"


def test_change_password_flow(auth_client):
    wrong = auth_client.post(
        "/profile/password",
        data={
            "current_password": "wrong-password",
            "new_password": "newpassword123",
            "confirm_password": "newpassword123",
        },
        follow_redirects=True,
    )
    assert b"current password is incorrect" in wrong.data

    changed = auth_client.post(
        "/profile/password",
        data={
            "current_password": "password123",
            "new_password": "newpassword123",
            "confirm_password": "newpassword123",
        },
        follow_redirects=True,
    )
    assert b"Password changed successfully" in changed.data

    auth_client.post("/auth/logout")
    old = login_user(auth_client, password="password123")
    assert b"Invalid email or password" in old.data
    new = login_user(auth_client, password="newpassword123")
    assert b"Dashboard" in new.data
