from __future__ import annotations

import io
from datetime import date

from sqlalchemy import select

from app.extensions import db
from app.models import StudyMaterial, User
from app.services import s3_service
from app.services.s3_service import StorageError
from tests.conftest import create_course, create_task


def _course_and_user():
    user = db.session.scalar(select(User))
    course = create_course(user.id)
    return user, course


def test_valid_upload_creates_s3_object_and_metadata(auth_client, monkeypatch):
    user, course = _course_and_user()
    uploaded = {}

    def fake_upload(file_obj, key, content_type):
        uploaded["key"] = key
        uploaded["content_type"] = content_type
        uploaded["bytes"] = file_obj.read()

    monkeypatch.setattr(s3_service, "upload_file", fake_upload)

    response = auth_client.post(
        "/materials/upload",
        data={
            "title": "Lecture 1 notes",
            "course_id": course.id,
            "description": "Intro material",
            "file": (io.BytesIO(b"%PDF-1.4 fake pdf"), "lecture1.pdf"),
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )

    assert response.status_code == 200
    assert b"uploaded" in response.data
    material = db.session.scalar(select(StudyMaterial))
    assert material is not None
    assert material.user_id == user.id
    assert material.course_id == course.id
    assert material.original_filename == "lecture1.pdf"
    assert material.file_size == len(b"%PDF-1.4 fake pdf")
    assert material.s3_key.startswith(
        f"materials/user-{user.id}/course-{course.id}/"
    )
    assert uploaded["key"] == material.s3_key


def test_upload_rejects_disallowed_extension(auth_client, monkeypatch):
    _, course = _course_and_user()
    called = {"count": 0}

    def fake_upload(*args, **kwargs):
        called["count"] += 1

    monkeypatch.setattr(s3_service, "upload_file", fake_upload)

    response = auth_client.post(
        "/materials/upload",
        data={
            "title": "Bad file",
            "course_id": course.id,
            "file": (io.BytesIO(b"payload"), "malware.exe"),
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert b"Unsupported file type" in response.data
    assert called["count"] == 0
    assert db.session.scalar(select(db.func.count(StudyMaterial.id))) == 0


def test_upload_s3_failure_leaves_no_row(auth_client, monkeypatch):
    _, course = _course_and_user()

    def fail_upload(*args, **kwargs):
        raise StorageError("Cloud storage is unavailable.")

    monkeypatch.setattr(s3_service, "upload_file", fail_upload)

    response = auth_client.post(
        "/materials/upload",
        data={
            "title": "Notes",
            "course_id": course.id,
            "file": (io.BytesIO(b"%PDF-1.4"), "notes.pdf"),
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert b"Cloud storage is unavailable" in response.data
    assert db.session.scalar(select(db.func.count(StudyMaterial.id))) == 0


def test_download_redirects_to_presigned_url(auth_client, monkeypatch):
    user, course = _course_and_user()
    material = StudyMaterial(
        user_id=user.id,
        course_id=course.id,
        title="Slides",
        original_filename="slides.pdf",
        s3_key=f"materials/user-{user.id}/course-{course.id}/abc.pdf",
        file_type="application/pdf",
        file_size=10,
    )
    db.session.add(material)
    db.session.commit()

    monkeypatch.setattr(
        s3_service,
        "generate_download_url",
        lambda key, filename: "https://example.com/presigned",
    )

    response = auth_client.get(f"/materials/{material.id}/download")
    assert response.status_code == 302
    assert response.headers["Location"] == "https://example.com/presigned"


def test_delete_removes_metadata_and_calls_s3(auth_client, monkeypatch):
    user, course = _course_and_user()
    material = StudyMaterial(
        user_id=user.id,
        course_id=course.id,
        title="Slides",
        original_filename="slides.pdf",
        s3_key=f"materials/user-{user.id}/course-{course.id}/abc.pdf",
        file_type="application/pdf",
        file_size=10,
    )
    db.session.add(material)
    db.session.commit()
    material_id = material.id

    deleted = {"key": None}
    monkeypatch.setattr(
        s3_service,
        "delete_object",
        lambda key: deleted.update({"key": key}) or True,
    )

    response = auth_client.post(
        f"/materials/{material_id}/delete", follow_redirects=True
    )
    assert b"deleted" in response.data
    assert deleted["key"] == material.s3_key
    assert db.session.get(StudyMaterial, material_id) is None
