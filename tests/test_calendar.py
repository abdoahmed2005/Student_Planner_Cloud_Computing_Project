from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import select

from app.extensions import db
from app.models import User
from tests.conftest import create_course, create_task, create_user, login_user


def test_calendar_events_only_include_current_users_tasks(app, auth_client):
    owner = db.session.scalar(select(User))
    course = create_course(owner.id)
    create_task(
        owner.id,
        course.id,
        "Owner deadline",
        date.today() + timedelta(days=2),
    )

    other = create_user()
    other_course = create_course(other.id, code="OTH101")
    create_task(
        other.id,
        other_course.id,
        "Other deadline",
        date.today() + timedelta(days=3),
    )

    response = auth_client.get("/calendar/events.json")
    assert response.status_code == 200
    payload = response.get_json()
    titles = {event["title"] for event in payload}
    assert "Owner deadline" in titles
    assert "Other deadline" not in titles
    event = next(item for item in payload if item["title"] == "Owner deadline")
    assert event["allDay"] is True
    assert "/tasks/" in event["url"]
    assert "focus=" in event["url"]
