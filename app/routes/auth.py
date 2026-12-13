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
from flask_login import current_user, login_required, login_user, logout_user
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from werkzeug.security import check_password_hash, generate_password_hash

from app.extensions import db, limiter
from app.models import User
from app.services import email_service
from app.services.oauth_service import get_client, resolve_oauth_user
from app.services.security import (
    generate_reset_token,
    load_reset_token,
    password_expired,
    password_stamp,
    utcnow,
)
from app.services.validation import (
    clean,
    is_safe_redirect,
    validate_email,
    validate_password,
)

auth_bp = Blueprint("auth", __name__, url_prefix="/auth")

# Endpoints a signed-in user may reach while their password is expired.
EXPIRY_SAFE_ENDPOINTS = {
    "auth.expired_password",
    "auth.forgot_password",
    "auth.login",
    "auth.logout",
    "auth.reset_password",
    "healthz",
    "static",
}


def _start_session(user: User) -> None:
    """Log a user in and remember which password version the session uses."""
    session.permanent = True
    session["pw_stamp"] = password_stamp(user)
    login_user(user)


def _reset_url(token: str) -> str:
    base = (current_app.config.get("APP_BASE_URL") or "").rstrip("/")
    path = url_for("auth.reset_password", token=token)
    if base:
        return f"{base}{path}"
    return url_for("auth.reset_password", token=token, _external=True)


@auth_bp.before_app_request
def enforce_password_policy():
    """Sign out stale sessions and force expired passwords to be changed."""
    if not current_user.is_authenticated:
        return None

    endpoint = request.endpoint or ""
    if endpoint in EXPIRY_SAFE_ENDPOINTS:
        return None

    expected_stamp = password_stamp(current_user)
    if session.get("pw_stamp") != expected_stamp:
        logout_user()
        session.clear()
        flash(
            "Your password changed, so this session was signed out. "
            "Please log in again.",
            "info",
        )
        return redirect(url_for("auth.login"))

    if password_expired(current_user):
        max_age = current_app.config.get("PASSWORD_MAX_AGE_DAYS", 90)
        flash(
            f"Your password is more than {max_age} days old. "
            "Please choose a new one to continue.",
            "warning",
        )
        return redirect(url_for("auth.expired_password"))

    return None


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard.index"))

    errors: dict[str, str] = {}
    form = {"full_name": "", "email": ""}

    if request.method == "POST":
        full_name = clean(request.form.get("full_name"))
        email = clean(request.form.get("email")).lower()
        password = request.form.get("password") or ""
        confirm = request.form.get("confirm_password") or ""
        form = {"full_name": full_name, "email": email}

        if len(full_name) < 2:
            errors["full_name"] = "Enter your full name."
        elif len(full_name) > 120:
            errors["full_name"] = "Full name is too long (120 characters max)."

        email_error = validate_email(email)
        if email_error:
            errors["email"] = email_error

        password_error = validate_password(password)
        if password_error:
            errors["password"] = password_error
        elif password != confirm:
            errors["confirm_password"] = "Passwords do not match."

        if not errors:
            existing = db.session.scalar(
                select(User).where(func.lower(User.email) == email)
            )
            if existing:
                errors["email"] = "An account with this email already exists."

        if not errors:
            user = User(
                full_name=full_name,
                email=email,
                password_hash=generate_password_hash(password),
                password_changed_at=utcnow(),
            )
            db.session.add(user)
            try:
                db.session.commit()
            except IntegrityError:
                db.session.rollback()
                errors["email"] = "An account with this email already exists."
            else:
                _start_session(user)
                flash("Your account is ready. Welcome to StudyHub!", "success")
                return redirect(url_for("dashboard.index"))

    return render_template(
        "auth/register.html", form=form, errors=errors
    )


@auth_bp.route("/login", methods=["GET", "POST"])
@limiter.limit(
    lambda: current_app.config.get("RATELIMIT_LOGIN", "10 per minute"),
    methods=["POST"],
)
def login():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard.index"))

    errors: dict[str, str] = {}
    form = {"email": ""}
    next_url = request.args.get("next") or request.form.get("next")

    if request.method == "POST":
        email = clean(request.form.get("email")).lower()
        password = request.form.get("password") or ""
        form = {"email": email}

        if not email:
            errors["email"] = "Email address is required."
        if not password:
            errors["password"] = "Password is required."

        if not errors:
            user = db.session.scalar(
                select(User).where(func.lower(User.email) == email)
            )
            if user is None:
                errors["form"] = "Invalid email or password."
            elif not user.password_hash:
                provider = (user.auth_provider or "a social provider").title()
                errors["form"] = (
                    f"This account uses {provider} sign-in. Use the {provider} "
                    "button below, or use Forgot password to set a local password."
                )
            elif not check_password_hash(user.password_hash, password):
                errors["form"] = "Invalid email or password."
            else:
                _start_session(user)
                flash(f"Welcome back, {user.full_name.split()[0]}!", "success")
                if is_safe_redirect(next_url):
                    return redirect(next_url)
                return redirect(url_for("dashboard.index"))

    return render_template(
        "auth/login.html", form=form, errors=errors, next_url=next_url
    )


@auth_bp.post("/logout")
def logout():
    logout_user()
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("auth.login"))


@auth_bp.route("/oauth/<provider>")
@limiter.limit("20 per minute")
def oauth_login(provider: str):
    client = get_client(provider)
    if client is None:
        if provider == "google":
            flash(
                "Google sign-in is not configured yet. Add GOOGLE_CLIENT_ID and "
                "GOOGLE_CLIENT_SECRET to .env, then restart the app.",
                "warning",
            )
        else:
            flash("That sign-in provider is not available.", "warning")
        return redirect(url_for("auth.login"))
    next_url = request.args.get("next")
    if next_url in {None, "", "None", "null"}:
        next_url = None
    if is_safe_redirect(next_url):
        session["oauth_next"] = next_url
    redirect_uri = url_for("auth.oauth_callback", provider=provider, _external=True)
    try:
        return client.authorize_redirect(redirect_uri)
    except Exception:
        current_app.logger.exception("Could not start OAuth flow for %s", provider)
        flash("That sign-in provider is unavailable right now.", "danger")
        return redirect(url_for("auth.login"))


@auth_bp.route("/oauth/<provider>/callback")
@limiter.limit("30 per minute")
def oauth_callback(provider: str):
    client = get_client(provider)
    if client is None:
        if provider == "google":
            flash(
                "Google sign-in is not configured yet. Add GOOGLE_CLIENT_ID and "
                "GOOGLE_CLIENT_SECRET to .env, then restart the app.",
                "warning",
            )
        else:
            flash("That sign-in provider is not available.", "warning")
        return redirect(url_for("auth.login"))
    try:
        token = client.authorize_access_token()
        userinfo = token.get("userinfo")
        if not userinfo:
            try:
                userinfo = client.userinfo(token=token)
            except Exception:
                userinfo = None
    except Exception:
        current_app.logger.exception("OAuth callback failed for %s", provider)
        flash("Sign-in could not be completed. Please try again.", "danger")
        return redirect(url_for("auth.login"))

    user, error = resolve_oauth_user(provider, token, userinfo)
    if error or user is None:
        flash(error or "Sign-in could not be completed.", "danger")
        return redirect(url_for("auth.login"))

    _start_session(user)
    flash(f"Welcome, {user.full_name.split()[0]}!", "success")
    next_url = session.pop("oauth_next", None)
    if is_safe_redirect(next_url):
        return redirect(next_url)
    return redirect(url_for("dashboard.index"))


@auth_bp.route("/forgot-password", methods=["GET", "POST"])
@limiter.limit(
    lambda: current_app.config.get("RATELIMIT_FORGOT", "5 per hour"),
    methods=["POST"],
)
def forgot_password():
    """Request a reset link. The response never reveals whether an account exists."""
    errors: dict[str, str] = {}
    form = {"email": ""}
    dev_link = session.pop("dev_reset_link", None)

    if request.method == "POST":
        email = clean(request.form.get("email")).lower()
        form = {"email": email}
        email_error = validate_email(email)
        if email_error:
            errors["email"] = email_error
        else:
            user = db.session.scalar(
                select(User).where(func.lower(User.email) == email)
            )
            if user is not None:
                token = generate_reset_token(user)
                reset_url = _reset_url(token)
                result = email_service.send_password_reset(user, reset_url)
                if current_app.debug and result.mode == "console":
                    # Local development convenience only; never shown when
                    # the app is running with debug disabled.
                    session["dev_reset_link"] = reset_url

            flash(
                "If that email is registered, a reset link is on its way. "
                "Check your inbox and spam folder.",
                "info",
            )
            return redirect(url_for("auth.forgot_password"))

    return render_template(
        "auth/forgot_password.html",
        form=form,
        errors=errors,
        dev_link=dev_link,
        reset_max_minutes=max(
            1, int(current_app.config.get("PASSWORD_RESET_MAX_AGE", 3600)) // 60
        ),
    )


@auth_bp.route("/reset-password/<token>", methods=["GET", "POST"])
def reset_password(token: str):
    user = load_reset_token(token)
    if user is None:
        return (
            render_template(
                "auth/reset_password.html",
                token=token,
                invalid=True,
                errors={},
                form={},
            ),
            400,
        )

    errors: dict[str, str] = {}
    form: dict[str, str] = {}

    if request.method == "POST":
        password = request.form.get("password") or ""
        confirm = request.form.get("confirm_password") or ""

        password_error = validate_password(password)
        if password_error:
            errors["password"] = password_error
        elif user.password_hash and check_password_hash(user.password_hash, password):
            errors["password"] = (
                "Choose a password different from your current one."
            )
        elif password != confirm:
            errors["confirm_password"] = "Passwords do not match."

        if not errors:
            user.password_hash = generate_password_hash(password)
            user.password_changed_at = utcnow()
            db.session.commit()
            if current_user.is_authenticated and current_user.id == user.id:
                session["pw_stamp"] = password_stamp(user)
            flash(
                "Your password has been reset. Please log in with your new "
                "password.",
                "success",
            )
            return redirect(url_for("auth.login"))

    return render_template(
        "auth/reset_password.html",
        token=token,
        invalid=False,
        errors=errors,
        form=form,
        reset_max_minutes=max(
            1, int(current_app.config.get("PASSWORD_RESET_MAX_AGE", 3600)) // 60
        ),
    )


@auth_bp.route("/password-expired", methods=["GET", "POST"])
@login_required
def expired_password():
    if not password_expired(current_user):
        return redirect(url_for("dashboard.index"))

    errors: dict[str, str] = {}
    form: dict[str, str] = {}

    if request.method == "POST":
        current_password = request.form.get("current_password") or ""
        password = request.form.get("password") or ""
        confirm = request.form.get("confirm_password") or ""

        has_password = bool(current_user.password_hash)
        if has_password:
            if not current_password:
                errors["current_password"] = "Enter your current password."
            elif not check_password_hash(
                current_user.password_hash, current_password
            ):
                errors["current_password"] = "Your current password is incorrect."
        else:
            # OAuth-only account setting a local password for the first time.
            current_password = ""

        password_error = validate_password(password)
        if password_error:
            errors["password"] = password_error
        elif has_password and password == current_password:
            errors["password"] = (
                "Choose a password different from your current one."
            )
        elif password != confirm:
            errors["confirm_password"] = "Passwords do not match."

        if not errors:
            current_user.password_hash = generate_password_hash(password)
            current_user.password_changed_at = utcnow()
            db.session.commit()
            session["pw_stamp"] = password_stamp(current_user)
            max_age = current_app.config.get("PASSWORD_MAX_AGE_DAYS", 90)
            flash(
                f"Password updated. Your next change will be required in "
                f"{max_age} days.",
                "success",
            )
            return redirect(url_for("dashboard.index"))

    return render_template(
        "auth/password_expired.html",
        errors=errors,
        form=form,
        max_age_days=current_app.config.get("PASSWORD_MAX_AGE_DAYS", 90),
    )
