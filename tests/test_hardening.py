from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from app import create_app
from app.services.timeutil import local_now, local_today, app_timezone
from tests.conftest import TestConfig


class HardenedConfig(TestConfig):
    APP_TIMEZONE = "Pacific/Kiritimati"  # UTC+14, far from UTC
    ENABLE_HSTS = True
    TRUST_PROXY_HEADERS = True
    RATELIMIT_ENABLED = False


class RateLimitedConfig(TestConfig):
    RATELIMIT_ENABLED = True
    RATELIMIT_STORAGE_URI = "memory://"
    RATELIMIT_FORGOT = "2 per minute"


def test_local_today_uses_configured_timezone(app):
    app.config["APP_TIMEZONE"] = "Pacific/Kiritimati"
    expected = datetime.now(ZoneInfo("Pacific/Kiritimati")).date()
    assert local_today() == expected
    assert local_now().tzinfo is not None
    assert app_timezone().key == "Pacific/Kiritimati"


def test_invalid_timezone_falls_back_to_utc(app):
    app.config["APP_TIMEZONE"] = "Not/AZone"
    assert app_timezone().key == "UTC"


def test_hsts_header_only_when_enabled(app):
    disabled = app.test_client().get("/healthz")
    assert "Strict-Transport-Security" not in disabled.headers

    app.config["ENABLE_HSTS"] = True
    enabled = app.test_client().get("/healthz")
    assert "max-age=31536000" in enabled.headers["Strict-Transport-Security"]


def test_proxy_headers_are_trusted_when_enabled():
    application = create_app(HardenedConfig)

    @application.get("/_scheme")
    def _scheme():
        from flask import request

        return {"scheme": request.scheme, "ip": request.remote_addr}

    response = application.test_client().get(
        "/_scheme",
        headers={
            "X-Forwarded-Proto": "https",
            "X-Forwarded-For": "203.0.113.7",
        },
    )
    payload = response.get_json()
    assert payload["scheme"] == "https"
    assert payload["ip"] == "203.0.113.7"


def test_forgot_password_is_rate_limited():
    from app.extensions import limiter

    application = create_app(RateLimitedConfig)
    client = application.test_client()
    limiter.reset()

    statuses = [
        client.post("/auth/forgot-password", data={"email": ""}).status_code
        for _ in range(3)
    ]
    assert statuses[0] != 429
    assert statuses[1] != 429
    assert statuses[2] == 429

    limiter.reset()
