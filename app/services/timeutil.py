"""Time helpers so date logic follows the configured app timezone.

Server clocks (including EC2) default to UTC, but students think in local
dates. Without this, a task due "today" can look overdue for a couple of hours
after local midnight. ``APP_TIMEZONE`` keeps the dashboard, filters, and
overdue badges consistent with the users' calendar.
"""

from __future__ import annotations

from datetime import date, datetime
from functools import lru_cache
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from flask import current_app, has_app_context

DEFAULT_TIMEZONE = "UTC"


@lru_cache(maxsize=16)
def _zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo(DEFAULT_TIMEZONE)


def app_timezone() -> ZoneInfo:
    name = DEFAULT_TIMEZONE
    if has_app_context():
        name = (current_app.config.get("APP_TIMEZONE") or DEFAULT_TIMEZONE).strip()
        if not name:
            name = DEFAULT_TIMEZONE
    return _zone(name)


def local_now() -> datetime:
    """Current time in the configured app timezone."""
    return datetime.now(app_timezone())


def local_today() -> date:
    """Today's date in the configured app timezone."""
    return local_now().date()
