from __future__ import annotations

import os
from datetime import date

import pytest
from werkzeug.security import generate_password_hash

from app import create_app
from app.config import Config
from app.extensions import db
from app.models import Course, Task, User


class TestConfig(Config):
    TESTING = True
    WTF_CSRF_ENABLED = False
    SECRET_KEY = "test-secret-key"
    SQLALCHEMY_DATABASE_URI = os.environ.get(
        "TEST_DATABASE_URL",
        "postgresql+psycopg://studyhub:studyhub_dev_password@127.0.0.1:5433/studyhub_test",
    )
    S3_BUCKET_NAME = "test-bucket"
    AWS_REGION = "us-east-1"
    S3_PRESIGN_EXPIRY = 300
    MAX_UPLOAD_MB = 25
    MAX_CONTENT_LENGTH = 25 * 1024 * 1024
    PASSWORD_MAX_AGE_DAYS = 90
    PASSWORD_RESET_MAX_AGE = 3600
    MAIL_SERVER = ""
    APP_BASE_URL = ""
    MAIL_USE_SSL = False
    MAIL_MAX_ATTEMPTS = 1
    APP_TIMEZONE = "UTC"
    TRUST_PROXY_HEADERS = False
    ENABLE_HSTS = False
    RATELIMIT_ENABLED = False
    # Real credentials may exist in the developer's .env. Keep tests
    # deterministic: only tests that set these explicitly see a provider.
    GOOGLE_CLIENT_ID = ""
    GOOGLE_CLIENT_SECRET = ""
    MICROSOFT_CLIENT_ID = ""
    MICROSOFT_CLIENT_SECRET = ""
    MICROSOFT_TENANT = "common"


@pytest.fixture()
def app():
    application = create_app(TestConfig)

    @application.before_request
    def _clear_login_cache():
        # The test fixture holds an application context for the whole test.
        # Flask-Login caches the user on ``g``, which would otherwise leak
        # between test clients. Real requests get a fresh app context.
        from flask import g

        g.pop("_login_user", None)

    @application.teardown_request
    def _clear_login_cache_after(exception=None):
        from flask import g

        g.pop("_login_user", None)

    with application.app_context():
        db.session.remove()
        db.drop_all()
        db.create_all()
        yield application
        db.session.remove()
        db.drop_all()
        db.engine.dispose()


@pytest.fixture()
def client(app):
    return app.test_client()


def register_user(
    client,
    email: str = "student@example.com",
    password: str = "password123",
    full_name: str = "Test Student",
):
    return client.post(
        "/auth/register",
        data={
            "full_name": full_name,
            "email": email,
            "password": password,
            "confirm_password": password,
        },
        follow_redirects=True,
    )


def login_user(
    client,
    email: str = "student@example.com",
    password: str = "password123",
):
    return client.post(
        "/auth/login",
        data={"email": email, "password": password},
        follow_redirects=True,
    )


def create_user(
    email: str = "other@example.com",
    password: str = "password123",
    full_name: str = "Other Student",
) -> User:
    user = User(
        full_name=full_name,
        email=email,
        password_hash=generate_password_hash(password),
    )
    db.session.add(user)
    db.session.commit()
    return user


def create_course(
    user_id: int,
    code: str = "CSE101",
    name: str = "Introduction to Computer Science",
) -> Course:
    course = Course(
        user_id=user_id,
        course_name=name,
        course_code=code,
        semester="Fall 2026",
    )
    db.session.add(course)
    db.session.commit()
    return course


def create_task(
    user_id: int,
    course_id: int,
    title: str = "Sample task",
    due_date: date | None = None,
    status: str = "Pending",
    priority: str = "Medium",
) -> Task:
    task = Task(
        user_id=user_id,
        course_id=course_id,
        title=title,
        due_date=due_date or date.today(),
        status=status,
        priority=priority,
    )
    db.session.add(task)
    db.session.commit()
    return task


@pytest.fixture()
def auth_client(client):
    register_user(client)
    return client
