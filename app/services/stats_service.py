"""Dashboard and progress aggregation queries."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import case, func, select

from app.constants import (
    STATUS_COMPLETED,
    STATUS_IN_PROGRESS,
    STATUS_PENDING,
)
from app.extensions import db
from app.models import Course, Task
from app.services.timeutil import local_today


def priority_case():
    return case(
        (Task.priority == "High", 0),
        (Task.priority == "Medium", 1),
        else_=2,
    )


def course_progress_map(user_id: int) -> dict[int, dict[str, int]]:
    rows = db.session.execute(
        select(Task.course_id, Task.status, func.count(Task.id))
        .where(Task.user_id == user_id)
        .group_by(Task.course_id, Task.status)
    ).all()

    progress: dict[int, dict[str, int]] = {}
    for course_id, status, count in rows:
        item = progress.setdefault(course_id, {"total": 0, "completed": 0})
        item["total"] += count
        if status == STATUS_COMPLETED:
            item["completed"] += count

    for item in progress.values():
        item["pct"] = (
            round(item["completed"] * 100 / item["total"])
            if item["total"]
            else 0
        )
    return progress


def dashboard_data(user_id: int) -> dict:
    today = local_today()
    week_end = today + timedelta(days=7)

    status_counts = dict(
        db.session.execute(
            select(Task.status, func.count(Task.id))
            .where(Task.user_id == user_id)
            .group_by(Task.status)
        ).all()
    )

    total_tasks = sum(status_counts.values())
    completed = status_counts.get(STATUS_COMPLETED, 0)

    total_courses = (
        db.session.scalar(
            select(func.count(Course.id)).where(Course.user_id == user_id)
        )
        or 0
    )
    overdue_count = (
        db.session.scalar(
            select(func.count(Task.id)).where(
                Task.user_id == user_id,
                Task.status != STATUS_COMPLETED,
                Task.due_date < today,
            )
        )
        or 0
    )

    upcoming_tasks = db.session.scalars(
        select(Task)
        .where(
            Task.user_id == user_id,
            Task.status != STATUS_COMPLETED,
            Task.due_date >= today,
            Task.due_date <= week_end,
        )
        .order_by(Task.due_date, priority_case())
        .limit(5)
    ).all()

    today_tasks = db.session.scalars(
        select(Task)
        .where(
            Task.user_id == user_id,
            Task.status != STATUS_COMPLETED,
            Task.due_date == today,
        )
        .order_by(priority_case(), Task.title)
    ).all()

    recent_tasks = db.session.scalars(
        select(Task)
        .where(Task.user_id == user_id)
        .order_by(Task.updated_at.desc())
        .limit(8)
    ).all()

    courses = db.session.scalars(
        select(Course)
        .where(Course.user_id == user_id)
        .order_by(Course.course_code)
    ).all()
    progress = course_progress_map(user_id)

    course_rows = []
    for course in courses:
        stats = progress.get(
            course.id, {"total": 0, "completed": 0, "pct": 0}
        )
        course_rows.append({"course": course, **stats})

    return {
        "total_courses": total_courses,
        "total_tasks": total_tasks,
        "pending_count": status_counts.get(STATUS_PENDING, 0),
        "in_progress_count": status_counts.get(STATUS_IN_PROGRESS, 0),
        "completed_count": completed,
        "overdue_count": overdue_count,
        "completion_pct": (
            round(completed * 100 / total_tasks) if total_tasks else 0
        ),
        "upcoming_tasks": upcoming_tasks,
        "today_tasks": today_tasks,
        "recent_tasks": recent_tasks,
        "course_rows": course_rows,
    }
