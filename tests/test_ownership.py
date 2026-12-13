from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import select

from app.extensions import db
from app.models import Course, StudyMaterial, Task, User
from tests.conftest import create_course, create_task, create_user, register_user


def test_second_user_cannot_access_first_users_records(app, auth_client):
    owner = db.session.scalar(select(User))
    course = create_course(owner.id)
    task = create_task(
        owner.id,
        course.id,
        "Private task",
        date.today() + timedelta(days=1),
    )
    material = StudyMaterial(
        user_id=owner.id,
        course_id=course.id,
        title="Private slides",
        original_filename="slides.pdf",
        s3_key=f"materials/user-{owner.id}/course-{course.id}/private.pdf",
        file_type="application/pdf",
        file_size=42,
    )
    db.session.add(material)
    db.session.commit()

    other_client = app.test_client()
    register_user(
        other_client,
        email="second@example.com",
        full_name="Second Student",
    )

    assert other_client.get(f"/courses/{course.id}").status_code == 404
    assert (
        other_client.post(
            f"/courses/{course.id}/edit",
            data={"course_name": "Hijacked", "course_code": "HACK1"},
        ).status_code
        == 404
    )
    assert (
        other_client.post(f"/courses/{course.id}/delete").status_code == 404
    )

    assert (
        other_client.post(
            f"/tasks/{task.id}/status", data={"status": "Completed"}
        ).status_code
        == 404
    )
    assert (
        other_client.post(
            f"/tasks/{task.id}/edit",
            data={
                "title": "Hijacked",
                "course_id": course.id,
                "due_date": date.today().isoformat(),
                "priority": "Low",
                "status": "Pending",
            },
        ).status_code
        == 404
    )
    assert (
        other_client.post(f"/tasks/{task.id}/delete").status_code == 404
    )
    assert (
        other_client.get(f"/materials/{material.id}/download").status_code
        == 404
    )
    assert (
        other_client.post(f"/materials/{material.id}/delete").status_code
        == 404
    )

    db.session.expire_all()
    assert db.session.get(Course, course.id) is not None
    assert db.session.get(Task, task.id).status == "Pending"
    assert db.session.get(StudyMaterial, material.id) is not None
