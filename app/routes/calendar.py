from __future__ import annotations

from flask import Blueprint, jsonify, render_template, url_for
from flask_login import current_user, login_required
from sqlalchemy import select

from app.constants import STATUS_COMPLETED
from app.extensions import db
from app.models import Task

calendar_bp = Blueprint("calendar", __name__)


@calendar_bp.get("/calendar")
@login_required
def index():
    return render_template("calendar/index.html")


@calendar_bp.get("/calendar/events.json")
@login_required
def events():
    tasks = db.session.scalars(
        select(Task)
        .where(Task.user_id == current_user.id)
        .order_by(Task.due_date, Task.title)
    ).all()

    payload = []
    for task in tasks:
        if task.is_overdue:
            class_name = "fc-event-overdue"
        elif task.status == STATUS_COMPLETED:
            class_name = "fc-event-completed"
        else:
            class_name = f"fc-event-{task.priority.lower()}"

        payload.append(
            {
                "id": task.id,
                "title": task.title,
                "start": task.due_date.isoformat(),
                "allDay": True,
                "url": url_for("tasks.index", focus=task.id),
                "classNames": [class_name],
                "extendedProps": {
                    "status": task.status,
                    "priority": task.priority,
                    "course": task.course.course_code,
                },
            }
        )

    return jsonify(payload)
