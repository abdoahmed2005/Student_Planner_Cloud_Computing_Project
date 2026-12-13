from __future__ import annotations

from flask import (
    Blueprint,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_login import current_user, login_required
from sqlalchemy import func, select
from werkzeug.security import check_password_hash, generate_password_hash

from app.extensions import db
from app.models import Course, StudyMaterial, Task
from app.services.security import (
    password_changed_at,
    password_expires_at,
    password_stamp,
    utcnow,
)
from app.services.validation import clean, validate_password

profile_bp = Blueprint("profile", __name__, url_prefix="/profile")


def _context() -> dict:
    return {
        "name_form": {"full_name": current_user.full_name},
        "name_errors": {},
        "password_errors": {},
        "course_count": db.session.scalar(
            select(func.count(Course.id)).where(
                Course.user_id == current_user.id
            )
        )
        or 0,
        "task_count": db.session.scalar(
            select(func.count(Task.id)).where(
                Task.user_id == current_user.id
            )
        )
        or 0,
        "material_count": db.session.scalar(
            select(func.count(StudyMaterial.id)).where(
                StudyMaterial.user_id == current_user.id
            )
        )
        or 0,
        "password_changed_at": password_changed_at(current_user),
        "password_expires_at": password_expires_at(current_user),
        "password_max_age_days": current_app.config.get(
            "PASSWORD_MAX_AGE_DAYS", 90
        ),
    }


@profile_bp.get("")
@login_required
def index():
    return render_template("profile/index.html", **_context())


@profile_bp.post("")
@login_required
def update_name():
    context = _context()
    full_name = clean(request.form.get("full_name"))
    context["name_form"] = {"full_name": full_name}
    errors: dict[str, str] = {}

    if len(full_name) < 2:
        errors["full_name"] = "Enter your full name."
    elif len(full_name) > 120:
        errors["full_name"] = "Full name is too long (120 characters max)."

    if errors:
        context["name_errors"] = errors
        return render_template("profile/index.html", **context)

    current_user.full_name = full_name
    db.session.commit()
    flash("Profile updated.", "success")
    return redirect(url_for("profile.index"))


@profile_bp.post("/password")
@login_required
def change_password():
    context = _context()
    current_password = request.form.get("current_password") or ""
    new_password = request.form.get("new_password") or ""
    confirm = request.form.get("confirm_password") or ""
    errors: dict[str, str] = {}
    has_password = bool(current_user.password_hash)

    if has_password:
        if not current_password:
            errors["current_password"] = "Enter your current password."
        elif not check_password_hash(
            current_user.password_hash, current_password
        ):
            errors["current_password"] = "Your current password is incorrect."
    else:
        current_password = ""

    password_error = validate_password(new_password)
    if password_error:
        errors["new_password"] = password_error
    elif has_password and new_password == current_password:
        errors["new_password"] = "Choose a password different from your current one."
    elif new_password != confirm:
        errors["confirm_password"] = "Passwords do not match."

    if errors:
        context["password_errors"] = errors
        return render_template("profile/index.html", **context)

    current_user.password_hash = generate_password_hash(new_password)
    current_user.password_changed_at = utcnow()
    db.session.commit()
    session["pw_stamp"] = password_stamp(current_user)
    max_age = current_app.config.get("PASSWORD_MAX_AGE_DAYS", 90)
    flash(
        "Password set successfully. You can now sign in with email and password too."
        if not has_password
        else f"Password changed successfully. Your next change is due in {max_age} days.",
        "success",
    )
    return redirect(url_for("profile.index"))
