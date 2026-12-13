from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import select

from app.constants import STATUS_COMPLETED
from app.extensions import db
from app.models import Course, Task, User
from tests.conftest import create_course, create_task, create_user


def _setup(auth_client):
    user = db.session.scalar(select(User))
    course = create_course(user.id)
    return user, course


def test_task_crud_and_status_change(auth_client):
    user, course = _setup(auth_client)

    created = auth_client.post(
        "/tasks/",
        data={
            "title": "Finish assignment",
            "description": "Chapters 1-3",
            "course_id": course.id,
            "due_date": date.today().isoformat(),
            "priority": "High",
            "status": "Pending",
        },
        follow_redirects=True,
    )
    assert created.status_code == 200
    assert b"Finish assignment" in created.data

    task = db.session.scalar(select(Task))
    assert task.user_id == user.id
    assert task.course_id == course.id
    assert task.priority == "High"

    updated = auth_client.post(
        f"/tasks/{task.id}/status",
        data={"status": "Completed"},
        follow_redirects=True,
    )
    assert b"marked Completed" in updated.data
    db.session.refresh(task)
    assert task.status == STATUS_COMPLETED

    edited = auth_client.post(
        f"/tasks/{task.id}/edit",
        data={
            "title": "Finish assignment early",
            "description": "Done",
            "course_id": course.id,
            "due_date": (date.today() + timedelta(days=2)).isoformat(),
            "priority": "Low",
            "status": "In Progress",
        },
        follow_redirects=True,
    )
    assert b"Task updated" in edited.data
    db.session.refresh(task)
    assert task.title == "Finish assignment early"
    assert task.status == "In Progress"

    deleted = auth_client.post(
        f"/tasks/{task.id}/delete", follow_redirects=True
    )
    assert b"deleted" in deleted.data
    assert db.session.get(Task, task.id) is None


def test_task_validation_rejects_bad_values(auth_client):
    _, course = _setup(auth_client)

    response = auth_client.post(
        "/tasks/",
        data={
            "title": "",
            "course_id": course.id,
            "due_date": "not-a-date",
            "priority": "Urgent",
            "status": "Done",
        },
    )
    assert b"Task title is required" in response.data
    assert b"Enter a valid due date" in response.data
    assert b"Choose a valid priority" in response.data
    assert b"Choose a valid status" in response.data
    assert db.session.scalar(select(db.func.count(Task.id))) == 0


def test_task_cannot_use_another_users_course(auth_client):
    _, _ = _setup(auth_client)

    other = create_user()
    other_course = create_course(other.id, code="OTH101")

    response = auth_client.post(
        "/tasks/",
        data={
            "title": "Sneaky task",
            "course_id": other_course.id,
            "due_date": date.today().isoformat(),
            "priority": "Low",
            "status": "Pending",
        },
    )
    assert b"Choose one of your courses" in response.data
    assert db.session.scalar(select(db.func.count(Task.id))) == 0


def test_task_filters_and_overdue(auth_client):
    user, course = _setup(auth_client)
    create_task(user.id, course.id, "Overdue task", date.today() - timedelta(days=2))
    create_task(user.id, course.id, "Today task", date.today())
    create_task(
        user.id,
        course.id,
        "Done task",
        date.today() - timedelta(days=1),
        status=STATUS_COMPLETED,
    )

    overdue = auth_client.get("/tasks/?status=Overdue")
    assert b"Overdue task" in overdue.data
    assert b"Done task" not in overdue.data

    search = auth_client.get("/tasks/?q=Today")
    assert b"Today task" in search.data
    assert b"Overdue task" not in search.data

    completed = auth_client.get("/tasks/?status=Completed")
    assert b"Done task" in completed.data
    assert b"Today task" not in completed.data
