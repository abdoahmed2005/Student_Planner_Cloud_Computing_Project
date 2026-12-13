from __future__ import annotations

from flask import (
    Blueprint,
    abort,
    flash,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_login import current_user, login_required
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models import Course
from app.services import s3_service
from app.services.s3_service import StorageError
from app.services.stats_service import course_progress_map
from app.services.validation import clean

courses_bp = Blueprint("courses", __name__, url_prefix="/courses")


def _owned_course(course_id: int) -> Course:
    course = db.session.scalar(
        select(Course).where(
            Course.id == course_id,
            Course.user_id == current_user.id,
        )
    )
    if course is None:
        abort(404)
    return course


def _validate_course(
    form, course: Course | None = None
) -> tuple[dict, dict[str, str]]:
    name = clean(form.get("course_name"))
    code = clean(form.get("course_code")).upper()
    instructor = clean(form.get("instructor"))
    semester = clean(form.get("semester"))
    description = clean(form.get("description"))

    data = {
        "course_name": name,
        "course_code": code,
        "instructor": instructor,
        "semester": semester,
        "description": description,
    }
    errors: dict[str, str] = {}

    if not name:
        errors["course_name"] = "Course name is required."
    elif len(name) > 150:
        errors["course_name"] = "Course name is too long (150 characters max)."

    if not code:
        errors["course_code"] = "Course code is required."
    elif len(code) > 20:
        errors["course_code"] = "Course code is too long (20 characters max)."

    if len(instructor) > 120:
        errors["instructor"] = "Instructor name is too long (120 characters max)."
    if len(semester) > 50:
        errors["semester"] = "Semester is too long (50 characters max)."
    if len(description) > 2000:
        errors["description"] = "Description is too long (2000 characters max)."

    if not errors:
        stmt = select(Course.id).where(
            Course.user_id == current_user.id,
            func.upper(Course.course_code) == code,
        )
        if course is not None:
            stmt = stmt.where(Course.id != course.id)
        if db.session.scalar(stmt) is not None:
            errors["course_code"] = "You already have a course with this code."

    return data, errors


def _list_context() -> dict:
    courses = db.session.scalars(
        select(Course)
        .where(Course.user_id == current_user.id)
        .order_by(Course.course_code)
    ).all()
    return {
        "courses": courses,
        "progress": course_progress_map(current_user.id),
        "open_modal": None,
        "form": {},
        "errors": {},
        "edit_course": None,
    }


def _render_list(**overrides):
    context = _list_context()
    context.update(overrides)
    return render_template("courses/list.html", **context)


@courses_bp.get("/")
@login_required
def index():
    context = _list_context()
    if request.args.get("new"):
        context["open_modal"] = "courseCreateModal"
    edit_id = request.args.get("edit", type=int)
    if edit_id:
        context["edit_course"] = _owned_course(edit_id)
        context["open_modal"] = "courseEditModal"
    return render_template("courses/list.html", **context)


@courses_bp.post("/")
@login_required
def create():
    data, errors = _validate_course(request.form)
    if errors:
        return _render_list(
            form=data, errors=errors, open_modal="courseCreateModal"
        )

    course = Course(
        user_id=current_user.id,
        course_name=data["course_name"],
        course_code=data["course_code"],
        description=data["description"] or None,
        instructor=data["instructor"] or None,
        semester=data["semester"] or None,
    )
    db.session.add(course)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        errors["course_code"] = "You already have a course with this code."
        return _render_list(
            form=data, errors=errors, open_modal="courseCreateModal"
        )

    flash(f"Course {course.course_code} created.", "success")
    return redirect(url_for("courses.detail", course_id=course.id))


@courses_bp.get("/<int:course_id>")
@login_required
def detail(course_id: int):
    course = _owned_course(course_id)
    tasks = sorted(
        course.tasks,
        key=lambda task: (task.due_date, task.title.lower()),
    )
    materials = list(course.materials)
    stats = course_progress_map(current_user.id).get(
        course.id, {"total": 0, "completed": 0, "pct": 0}
    )
    return render_template(
        "courses/detail.html",
        course=course,
        tasks=tasks,
        materials=materials,
        stats=stats,
    )


@courses_bp.post("/<int:course_id>/edit")
@login_required
def edit(course_id: int):
    course = _owned_course(course_id)
    data, errors = _validate_course(request.form, course=course)
    if errors:
        return _render_list(
            form=data,
            errors=errors,
            open_modal="courseEditModal",
            edit_course=course,
        )

    course.course_name = data["course_name"]
    course.course_code = data["course_code"]
    course.description = data["description"] or None
    course.instructor = data["instructor"] or None
    course.semester = data["semester"] or None

    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        errors["course_code"] = "You already have a course with this code."
        return _render_list(
            form=data,
            errors=errors,
            open_modal="courseEditModal",
            edit_course=course,
        )

    flash("Course updated.", "success")
    return redirect(url_for("courses.detail", course_id=course.id))


@courses_bp.post("/<int:course_id>/delete")
@login_required
def delete(course_id: int):
    course = _owned_course(course_id)
    course_name = course.course_name
    material_keys = [material.s3_key for material in course.materials]
    task_count = len(course.tasks)
    material_count = len(material_keys)

    db.session.delete(course)
    db.session.commit()

    storage_ok = True
    if material_keys:
        try:
            storage_ok = s3_service.delete_objects(material_keys)
        except StorageError:
            storage_ok = False

    detail = (
        f"Removed {task_count} task(s) and {material_count} material(s)."
    )
    if storage_ok:
        flash(f"Course {course_name} deleted. {detail}", "success")
    else:
        flash(
            f"Course {course_name} deleted, but some cloud files could not "
            f"be removed. {detail}",
            "warning",
        )
    return redirect(url_for("courses.index"))
