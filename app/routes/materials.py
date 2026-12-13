from __future__ import annotations

import mimetypes
import os
from urllib.parse import urlencode

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_login import current_user, login_required
from sqlalchemy import or_, select
from sqlalchemy.exc import SQLAlchemyError

from app.constants import ALLOWED_MIME_TYPES
from app.extensions import db
from app.models import Course, StudyMaterial
from app.services import s3_service
from app.services.s3_service import StorageError
from app.services.validation import (
    clean,
    file_extension,
    is_allowed_extension,
    is_safe_redirect,
    safe_filename,
)

materials_bp = Blueprint("materials", __name__, url_prefix="/materials")


def _owned_material(material_id: int) -> StudyMaterial:
    material = db.session.scalar(
        select(StudyMaterial).where(
            StudyMaterial.id == material_id,
            StudyMaterial.user_id == current_user.id,
        )
    )
    if material is None:
        abort(404)
    return material


def _list_context() -> dict:
    q = clean(request.args.get("q"))[:100]
    course_id = request.args.get("course", type=int)
    page = request.args.get("page", 1, type=int) or 1
    if page < 1:
        page = 1

    stmt = select(StudyMaterial).where(
        StudyMaterial.user_id == current_user.id
    )
    if q:
        pattern = f"%{q}%"
        stmt = stmt.where(
            or_(
                StudyMaterial.title.ilike(pattern),
                StudyMaterial.description.ilike(pattern),
                StudyMaterial.original_filename.ilike(pattern),
            )
        )
    if course_id:
        stmt = stmt.where(StudyMaterial.course_id == course_id)

    pagination = db.paginate(
        stmt.order_by(StudyMaterial.uploaded_at.desc()),
        page=page,
        per_page=12,
        error_out=False,
    )
    courses = db.session.scalars(
        select(Course)
        .where(Course.user_id == current_user.id)
        .order_by(Course.course_code)
    ).all()

    context = {
        "materials": pagination.items,
        "pagination": pagination,
        "courses": courses,
        "q": q,
        "course_id": course_id,
        "pagination_query": urlencode(
            {key: value for key, value in request.args.items() if key != "page"}
        ),
        "open_modal": None,
        "form": {},
        "errors": {},
        "max_upload_mb": current_app.config.get("MAX_UPLOAD_MB", 25),
    }

    if request.args.get("upload"):
        context["open_modal"] = "materialUploadModal"
        context["form"] = {
            "course_id": request.args.get("course", type=int) or ""
        }
    return context


def _render_list(**overrides):
    context = _list_context()
    context.update(overrides)
    return render_template("materials/list.html", **context)


def _redirect_back(default_endpoint: str):
    target = request.form.get("next")
    if is_safe_redirect(target):
        return redirect(target)
    if is_safe_redirect(request.referrer):
        return redirect(request.referrer)
    return redirect(url_for(default_endpoint))


@materials_bp.get("/")
@login_required
def index():
    return render_template("materials/list.html", **_list_context())


@materials_bp.post("/upload")
@login_required
def upload():
    title = clean(request.form.get("title"))
    description = clean(request.form.get("description"))
    course_raw = clean(request.form.get("course_id"))
    upload_file = request.files.get("file")

    errors: dict[str, str] = {}
    course = None
    course_id = None

    if not title:
        errors["title"] = "Material title is required."
    elif len(title) > 200:
        errors["title"] = "Title is too long (200 characters max)."
    if len(description) > 2000:
        errors["description"] = "Description is too long (2000 characters max)."

    try:
        course_id = int(course_raw)
    except (TypeError, ValueError):
        errors["course_id"] = "Choose one of your courses."

    if course_id is not None:
        course = db.session.scalar(
            select(Course).where(
                Course.id == course_id,
                Course.user_id == current_user.id,
            )
        )
        if course is None:
            errors["course_id"] = "Choose one of your courses."

    filename = ""
    size = 0
    content_type = "application/octet-stream"

    if upload_file is None or not upload_file.filename:
        errors["file"] = "Choose a file to upload."
    else:
        filename = upload_file.filename
        if not is_allowed_extension(filename):
            errors["file"] = (
                "Unsupported file type. Upload PDF, Office, text, or image files."
            )
        else:
            try:
                upload_file.stream.seek(0, os.SEEK_END)
                size = upload_file.stream.tell()
                upload_file.stream.seek(0)
            except (OSError, AttributeError):
                size = 0

            if size <= 0:
                errors["file"] = "The selected file is empty."
            elif size > current_app.config["MAX_CONTENT_LENGTH"]:
                errors["file"] = (
                    f"The file is larger than "
                    f"{current_app.config.get('MAX_UPLOAD_MB', 25)} MB."
                )

            mimetype = (upload_file.mimetype or "").lower()
            if (
                mimetype
                and mimetype not in ALLOWED_MIME_TYPES
                and not mimetype.startswith("image/")
            ):
                errors["file"] = "That file type is not supported."

            guessed, _ = mimetypes.guess_type(filename)
            content_type = (
                guessed
                if guessed and guessed != "application/octet-stream"
                else (upload_file.mimetype or "application/octet-stream")
            )

    data = {
        "title": title,
        "description": description,
        "course_id": course_id if course_id is not None else course_raw,
    }

    if errors:
        return _render_list(
            form=data, errors=errors, open_modal="materialUploadModal"
        )

    key = s3_service.build_key(current_user.id, course.id, filename)
    try:
        s3_service.upload_file(upload_file.stream, key, content_type)
    except StorageError as exc:
        errors["form"] = str(exc)
        return _render_list(
            form=data, errors=errors, open_modal="materialUploadModal"
        )

    material = StudyMaterial(
        user_id=current_user.id,
        course_id=course.id,
        title=title,
        description=description or None,
        original_filename=safe_filename(filename),
        s3_key=key,
        file_type=content_type,
        file_size=size,
    )
    db.session.add(material)
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        try:
            s3_service.delete_object(key)
        except StorageError:
            pass
        errors["form"] = "The material could not be saved. Please try again."
        return _render_list(
            form=data, errors=errors, open_modal="materialUploadModal"
        )

    flash(f"“{material.title}” uploaded.", "success")
    return _redirect_back("materials.index")


@materials_bp.get("/<int:material_id>/download")
@login_required
def download(material_id: int):
    material = _owned_material(material_id)
    try:
        url = s3_service.generate_download_url(
            material.s3_key, material.original_filename
        )
    except StorageError as exc:
        flash(str(exc), "danger")
        return redirect(url_for("materials.index"))
    return redirect(url)


@materials_bp.post("/<int:material_id>/delete")
@login_required
def delete(material_id: int):
    material = _owned_material(material_id)
    title = material.title
    key = material.s3_key

    db.session.delete(material)
    db.session.commit()

    try:
        storage_ok = s3_service.delete_object(key)
    except StorageError:
        storage_ok = False

    if storage_ok:
        flash(f"“{title}” deleted.", "success")
    else:
        flash(
            f"“{title}” was removed from the library, but the cloud file "
            "could not be deleted.",
            "warning",
        )
    return _redirect_back("materials.index")
