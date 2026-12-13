from __future__ import annotations

from app import create_app
from tests.conftest import TestConfig


def test_health_endpoint(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.get_json() == {"status": "ok"}


def test_csrf_is_enforced_when_enabled():
    class CSRFConfig(TestConfig):
        WTF_CSRF_ENABLED = True

    application = create_app(CSRFConfig)
    client = application.test_client()
    response = client.post(
        "/auth/register",
        data={
            "full_name": "No Token",
            "email": "notoken@example.com",
            "password": "password123",
            "confirm_password": "password123",
        },
    )
    assert response.status_code == 400
