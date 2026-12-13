from __future__ import annotations

from urllib.parse import urlencode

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
from sqlalchemy import or_, select
from sqlalchemy.exc import SQLAlchemyError

from app.constants import (
    PRIORITIES,
    STATUS_COMPLETED,
    STATUS_PENDING,
    STATUSES,
    TASK_FILTERS,
    TASKS_PER_PAGE,
)
from app.extensions import db
from app.models import Course, Task
from app.services.stats_service import priority_case
from app.services.timeutil import local_today
from app.services.validation import clean, is_safe_redirect, parse_date

tasks_bp = Blueprint("tasks", __name__, url_prefix="/tasks")


def _owned_task(task_id: int) -> Task:
    task = db.session.scalar(
        select(Task).where(
            Task.id == task_id,
            Task.user_id == current_user.id,
        )
    )
    if task is None:
        abort(404)
    return task


def _task_form(task: Task) -> dict:
    return {
        "title": task.title,
        "description": task.description or "",
        "course_id": task.course_id,
        "due_date": task.due_date.isoformat(),
        "priority": task.priority,
        "status": task.status,
    }


def _validate_task(form):
    title = clean(form.get("title"))
    description = clean(form.get("description"))
    due_raw = clean(form.get("due_date"))
    priority = clean(form.get("priority")) or "Medium"
    status = clean(form.get("status")) or STATUS_PENDING
    course_raw = clean(form.get("course_id"))

    errors: dict[str, str] = {}
    due = parse_date(due_raw)
    course = None
    course_id = None

    if not title:
        errors["title"] = "Task title is required."
    elif len(title) > 200:
        errors["title"] = "Task title is too long (200 characters max)."

    if len(description) > 4000:
        errors["description"] = "Description is too long (4000 characters max)."

    if due is None:
        errors["due_date"] = "Enter a valid due date."

    if priority not in PRIORITIES:
        errors["priority"] = "Choose a valid priority."

    if status not in STATUSES:
        errors["status"] = "Choose a valid status."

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

    data = {
        "title": title,
        "description": description,
        "due_date": due_raw,
        "priority": priority,
        "status": status,
        "course_id": course_id if course_id is not None else course_raw,
    }
    return data, errors, course, due


def _list_context() -> dict:
    q = clean(request.args.get("q"))[:100]
    status = request.args.get("status", "All")
    if status not in TASK_FILTERS:
        status = "All"
    priority = request.args.get("priority", "All")
    if priority not in {*PRIORITIES, "All"}:
        priority = "All"
    course_id = request.args.get("course", type=int)
    sort = request.args.get("sort", "due_asc")
    if sort not in {"due_asc", "due_desc", "priority", "created_desc"}:
        sort = "due_asc"
    page = request.args.get("page", 1, type=int) or 1
    if page < 1:
        page = 1

    stmt = select(Task).where(Task.user_id == current_user.id)

    if q:
        pattern = f"%{q}%"
        stmt = stmt.where(
            or_(Task.title.ilike(pattern), Task.description.ilike(pattern))
        )
    if status == "Overdue":
        stmt = stmt.where(
            Task.status != STATUS_COMPLETED,
            Task.due_date < local_today(),
        )
    elif status in STATUSES:
        stmt = stmt.where(Task.status == status)
    if priority in PRIORITIES:
        stmt = stmt.where(Task.priority == priority)
    if course_id:
        stmt = stmt.where(Task.course_id == course_id)

    if sort == "due_desc":
        order = [Task.due_date.desc(), priority_case()]
    elif sort == "priority":
        order = [
            priority_case(),
            Task.due_date.asc(),
            Task.title.asc(),
        ]
    elif sort == "created_desc":
        order = [Task.created_at.desc()]
    else:
        order = [
            Task.due_date.asc(),
            priority_case(),
            Task.title.asc(),
        ]

    pagination = db.paginate(
        stmt.order_by(*order),
        page=page,
        per_page=TASKS_PER_PAGE,
        error_out=False,
    )

    courses = db.session.scalars(
        select(Course)
        .where(Course.user_id == current_user.id)
        .order_by(Course.course_code)
    ).all()

    pagination_query = urlencode(
        {key: value for key, value in request.args.items() if key != "page"}
    )

    context = {
        "tasks": pagination.items,
        "pagination": pagination,
        "courses": courses,
        "q": q,
        "status": status,
        "priority": priority,
        "course_id": course_id,
        "sort": sort,
        "pagination_query": pagination_query,
        "open_modal": None,
        "form": {},
        "errors": {},
        "edit_task": None,
    }

    if request.args.get("new"):
        context["open_modal"] = "taskCreateModal"
        prefill_course = request.args.get("course", type=int)
        context["form"] = {"course_id": prefill_course or ""}

    focus_id = request.args.get("focus", type=int)
    if focus_id:
        focus_task = db.session.scalar(
            select(Task).where(
                Task.id == focus_id,
                Task.user_id == current_user.id,
            )
        )
        if focus_task is not None:
            context["edit_task"] = focus_task
            context["form"] = _task_form(focus_task)
            context["open_modal"] = "taskEditModal"

    return context


def _render_list(**overrides):
    context = _list_context()
    context.update(overrides)
    return render_template("tasks/list.html", **context)


def _redirect_back(default_endpoint: str):
    target = request.form.get("next")
    if is_safe_redirect(target):
        return redirect(target)
    if is_safe_redirect(request.referrer):
        return redirect(request.referrer)
    return redirect(url_for(default_endpoint))


@tasks_bp.get("/")
@login_required
def index():
    return render_template("tasks/list.html", **_list_context())


@tasks_bp.post("/")
@login_required
def create():
    data, errors, course, due = _validate_task(request.form)
    if errors:
        return _render_list(
            form=data, errors=errors, open_modal="taskCreateModal"
        )

    task = Task(
        user_id=current_user.id,
        course_id=course.id,
        title=data["title"],
        description=data["description"] or None,
        due_date=due,
        priority=data["priority"],
        status=data["status"],
    )
    db.session.add(task)
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        errors["form"] = "The task could not be saved. Please try again."
        return _render_list(
            form=data, errors=errors, open_modal="taskCreateModal"
        )

    flash(f"Task “{task.title}” created.", "success")
    return _redirect_back("tasks.index")


@tasks_bp.post("/<int:task_id>/edit")
@login_required
def edit(task_id: int):
    task = _owned_task(task_id)
    data, errors, course, due = _validate_task(request.form)
    if errors:
        return _render_list(
            form=data,
            errors=errors,
            open_modal="taskEditModal",
            edit_task=task,
        )

    task.course_id = course.id
    task.title = data["title"]
    task.description = data["description"] or None
    task.due_date = due
    task.priority = data["priority"]
    task.status = data["status"]

    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        errors["form"] = "The task could not be saved. Please try again."
        return _render_list(
            form=data,
            errors=errors,
            open_modal="taskEditModal",
            edit_task=task,
        )

    flash("Task updated.", "success")
    return _redirect_back("tasks.index")


@tasks_bp.post("/<int:task_id>/status")
@login_required
def update_status(task_id: int):
    task = _owned_task(task_id)
    new_status = clean(request.form.get("status"))
    if new_status not in STATUSES:
        flash("That task status is not valid.", "danger")
        return _redirect_back("tasks.index")

    task.status = new_status
    db.session.commit()
    flash(f"“{task.title}” marked {new_status}.", "success")
    return _redirect_back("tasks.index")


@tasks_bp.post("/<int:task_id>/delete")
@login_required
def delete(task_id: int):
    task = _owned_task(task_id)
    title = task.title
    db.session.delete(task)
    db.session.commit()
    flash(f"Task “{title}” deleted.", "success")
    return _redirect_back("tasks.index")
