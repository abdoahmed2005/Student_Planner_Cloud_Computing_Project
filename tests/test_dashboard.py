from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import select

from app.constants import STATUS_COMPLETED, STATUS_IN_PROGRESS, STATUS_PENDING
from app.extensions import db
from app.models import User
from app.services.stats_service import dashboard_data
from tests.conftest import create_course, create_task


def test_dashboard_statistics_and_deadlines(auth_client):
    user = db.session.scalar(select(User))
    course = create_course(user.id)

    create_task(
        user.id,
        course.id,
        "Overdue report",
        date.today() - timedelta(days=2),
    )
    create_task(
        user.id,
        course.id,
        "Today lab",
        date.today(),
        status=STATUS_IN_PROGRESS,
    )
    create_task(
        user.id,
        course.id,
        "Upcoming quiz",
        date.today() + timedelta(days=3),
    )
    create_task(
        user.id,
        course.id,
        "Finished reading",
        date.today() - timedelta(days=1),
        status=STATUS_COMPLETED,
    )
    create_task(
        user.id,
        course.id,
        "Far future project",
        date.today() + timedelta(days=10),
    )

    data = dashboard_data(user.id)
    assert data["total_courses"] == 1
    assert data["total_tasks"] == 5
    assert data["pending_count"] == 3
    assert data["in_progress_count"] == 1
    assert data["completed_count"] == 1
    assert data["overdue_count"] == 1
    assert data["completion_pct"] == 20
    assert len(data["upcoming_tasks"]) == 2
    assert len(data["today_tasks"]) == 1
    assert data["today_tasks"][0].title == "Today lab"

    page = auth_client.get("/")
    assert page.status_code == 200
    assert b"Upcoming deadlines" in page.data
    assert b"Today lab" in page.data


def test_completing_task_updates_dashboard(auth_client):
    user = db.session.scalar(select(User))
    course = create_course(user.id)
    task = create_task(user.id, course.id, "Read chapter", date.today())

    before = dashboard_data(user.id)
    assert before["completion_pct"] == 0

    auth_client.post(
        f"/tasks/{task.id}/status",
        data={"status": STATUS_COMPLETED},
        follow_redirects=True,
    )

    after = dashboard_data(user.id)
    assert after["completed_count"] == 1
    assert after["completion_pct"] == 100
    assert after["pending_count"] == 0
