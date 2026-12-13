from __future__ import annotations

from sqlalchemy import select

from app.extensions import db
from app.models import Course, User


def test_course_crud_and_duplicate_code(auth_client):
    user = db.session.scalar(select(User))

    created = auth_client.post(
        "/courses/",
        data={
            "course_name": "Database Systems",
            "course_code": "cse232",
            "instructor": "Dr. Smith",
            "semester": "Fall 2026",
            "description": "Relational databases",
        },
        follow_redirects=True,
    )
    assert created.status_code == 200
    assert b"Database Systems" in created.data

    course = db.session.scalar(select(Course))
    assert course is not None
    assert course.user_id == user.id
    assert course.course_code == "CSE232"

    duplicate = auth_client.post(
        "/courses/",
        data={"course_name": "Another", "course_code": "CSE232"},
    )
    assert b"already have a course" in duplicate.data
    assert db.session.scalar(select(db.func.count(Course.id))) == 1

    edited = auth_client.post(
        f"/courses/{course.id}/edit",
        data={
            "course_name": "Advanced Databases",
            "course_code": "CSE232",
            "instructor": "Dr. Jones",
            "semester": "Spring 2027",
            "description": "Updated",
        },
        follow_redirects=True,
    )
    assert b"Advanced Databases" in edited.data
    assert b"Course updated" in edited.data

    deleted = auth_client.post(
        f"/courses/{course.id}/delete", follow_redirects=True
    )
    assert b"deleted" in deleted.data
    assert db.session.get(Course, course.id) is None
