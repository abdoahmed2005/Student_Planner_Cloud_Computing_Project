"""Flask application factory."""

from __future__ import annotations

import logging
from datetime import datetime

import click
from flask import Flask, render_template
from flask_wtf.csrf import CSRFError
from sqlalchemy import text

from app.config import Config
from app.extensions import csrf, db, limiter, login_manager
from app.services.timeutil import local_now, local_today

logger = logging.getLogger(__name__)


def create_app(config_object=Config) -> Flask:
    app = Flask(__name__)
    app.config.from_object(config_object)

    if not app.config.get("SECRET_KEY"):
        raise RuntimeError(
            "SECRET_KEY is not configured. Copy .env.example to .env and set a value."
        )
    if not app.config.get("SQLALCHEMY_DATABASE_URI"):
        raise RuntimeError(
            "DATABASE_URL is not configured. Copy .env.example to .env and set a value."
        )

    db.init_app(app)
    login_manager.init_app(app)
    csrf.init_app(app)
    limiter.init_app(app)
    from app.services.oauth_service import init_oauth

    init_oauth(app)

    if app.config.get("TRUST_PROXY_HEADERS"):
        # Only trust one layer of X-Forwarded-* headers from our own proxy.
        from werkzeug.middleware.proxy_fix import ProxyFix

        app.wsgi_app = ProxyFix(
            app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_port=1
        )

    # Import models before create_all/CLI usage so metadata is populated.
    from app import models  # noqa: F401

    register_blueprints(app)
    register_cli(app)
    register_error_handlers(app)
    register_template_helpers(app)
    register_security_headers(app)

    @app.get("/healthz")
    def healthz():
        try:
            db.session.execute(text("SELECT 1"))
        except Exception:
            logger.exception("Health check failed")
            return {"status": "unavailable"}, 503
        return {"status": "ok"}, 200

    return app


def register_blueprints(app: Flask) -> None:
    from app.routes.auth import auth_bp
    from app.routes.calendar import calendar_bp
    from app.routes.courses import courses_bp
    from app.routes.dashboard import dashboard_bp
    from app.routes.materials import materials_bp
    from app.routes.profile import profile_bp
    from app.routes.tasks import tasks_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(dashboard_bp)
    app.register_blueprint(courses_bp)
    app.register_blueprint(tasks_bp)
    app.register_blueprint(materials_bp)
    app.register_blueprint(calendar_bp)
    app.register_blueprint(profile_bp)


def register_cli(app: Flask) -> None:
    @app.cli.command("init-db")
    def init_db_command() -> None:
        """Create database tables and apply small forward-compatible fixes."""
        db.create_all()
        _ensure_schema()
        click.echo("Database tables are ready.")

    @app.cli.command("check-db")
    def check_db_command() -> None:
        """Verify database connectivity."""
        db.session.execute(db.text("SELECT 1"))
        click.echo("Database connection is healthy.")

    @app.cli.command("send-test-email")
    @click.argument("recipient")
    def send_test_email_command(recipient: str) -> None:
        """Send a test message using the configured SMTP settings."""
        from app.services.email_service import send_test_message

        server = (app.config.get("MAIL_SERVER") or "").strip()
        if not server:
            raise click.ClickException(
                "MAIL_SERVER is blank, so StudyHub is in console mode. Set the "
                "MAIL_* values in .env to send real email."
            )
        port = app.config.get("MAIL_PORT", 587)
        click.echo(f"Sending test email through {server}:{port} ...")
        result = send_test_message(recipient)
        if not result.ok:
            raise click.ClickException(
                f"{result.detail}\nRun 'flask --app app check-mail' for an "
                "authentication-only diagnosis."
            )
        click.echo(result.detail)

    @app.cli.command("check-mail")
    def check_mail_command() -> None:
        """Authenticate to the SMTP server without sending a message."""
        from app.services.email_service import verify_connection

        server = (app.config.get("MAIL_SERVER") or "").strip()
        if not server:
            raise click.ClickException(
                "MAIL_SERVER is blank, so StudyHub is in console mode. Set "
                "the MAIL_* values in .env to test real delivery."
            )
        port = app.config.get("MAIL_PORT", 587)
        use_ssl = bool(app.config.get("MAIL_USE_SSL", False))
        use_tls = bool(app.config.get("MAIL_USE_TLS", True))
        click.echo(
            f"Connecting to {server}:{port} "
            f"(implicit TLS={use_ssl}, STARTTLS={use_tls})"
        )
        result = verify_connection()
        if not result.ok:
            raise click.ClickException(result.detail)
        click.echo(result.detail)

    @app.cli.command("notify-due-tasks")
    @click.option(
        "--date",
        "date_str",
        default=None,
        metavar="YYYY-MM-DD",
        help="Remind for tasks due on this exact date.",
    )
    @click.option(
        "--days-ahead",
        type=int,
        default=None,
        help=(
            "Days from today to look ahead when --date is omitted "
            "(default: REMINDER_DAYS_AHEAD)."
        ),
    )
    @click.option(
        "--dry-run",
        is_flag=True,
        help="Show how many emails would be sent without sending them.",
    )
    @click.option(
        "--force",
        is_flag=True,
        help="Send again even if a reminder already went out for this date.",
    )
    def notify_due_tasks_command(date_str, days_ahead, dry_run, force):
        """Email students about tasks due tomorrow (or the chosen date)."""
        from app.services.email_service import is_configured
        from app.services.reminder_service import send_due_task_reminders

        target = None
        if date_str:
            try:
                target = datetime.strptime(date_str, "%Y-%m-%d").date()
            except ValueError:
                raise click.ClickException(
                    "--date must look like 2026-12-11."
                )
        if days_ahead is not None and days_ahead < 0:
            raise click.ClickException("--days-ahead cannot be negative.")

        summary = send_due_task_reminders(
            target_date=target,
            days_ahead=days_ahead,
            dry_run=dry_run,
            force=force,
        )

        if summary.dry_run:
            click.echo(
                f"DRY RUN for {summary.target_date}: would email "
                f"{summary.students} student(s) about {summary.tasks} task(s); "
                f"{summary.skipped} already reminded."
            )
            return

        click.echo(
            f"Reminders for {summary.target_date}: {summary.students} "
            f"student(s), {summary.tasks} task(s)."
        )
        click.echo(
            f"  sent: {summary.sent} | console: {summary.console} | "
            f"failed: {summary.failed} | already reminded: {summary.skipped}"
        )
        if not is_configured():
            click.echo(
                "MAIL_SERVER is blank: messages were written to the application "
                "log (console mode)."
            )
        if summary.failures:
            for message in summary.failures:
                click.echo(f"  ! {message}", err=True)
            raise click.exceptions.Exit(1)


def _ensure_schema() -> None:
    """Add columns that ``create_all`` cannot add to existing tables.

    The project intentionally avoids a migration framework, so this keeps
    older databases usable after schema additions (password expiry, OAuth).
    """
    from sqlalchemy import inspect, text

    inspector = inspect(db.engine)
    if "users" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("users")}

    if "password_changed_at" not in columns:
        db.session.execute(
            text(
                "ALTER TABLE users "
                "ADD COLUMN password_changed_at TIMESTAMP WITH TIME ZONE"
            )
        )
        db.session.execute(
            text(
                "UPDATE users SET password_changed_at = NOW() "
                "WHERE password_changed_at IS NULL"
            )
        )
        db.session.execute(
            text(
                "ALTER TABLE users ALTER COLUMN password_changed_at SET NOT NULL"
            )
        )
        db.session.commit()
        columns.add("password_changed_at")

    # OAuth sign-in: allow passwordless accounts and record provider identity.
    if "auth_provider" not in columns:
        db.session.execute(
            text("ALTER TABLE users ADD COLUMN auth_provider VARCHAR(32)")
        )
        db.session.commit()
        columns.add("auth_provider")
    if "provider_sub" not in columns:
        db.session.execute(
            text("ALTER TABLE users ADD COLUMN provider_sub VARCHAR(255)")
        )
        db.session.commit()
        columns.add("provider_sub")
    if "password_hash" in columns:
        # create_all never alters an existing column; make it nullable for
        # OAuth-only accounts.
        db.session.execute(
            text("ALTER TABLE users ALTER COLUMN password_hash DROP NOT NULL")
        )
        db.session.commit()


def register_error_handlers(app: Flask) -> None:
    @app.errorhandler(CSRFError)
    def handle_csrf_error(error: CSRFError):
        return (
            render_template(
                "errors/400.html",
                message="Your session expired or the form was invalid. Please try again.",
            ),
            400,
        )

    @app.errorhandler(403)
    def forbidden(error):
        return render_template("errors/403.html"), 403

    @app.errorhandler(404)
    def not_found(error):
        return render_template("errors/404.html"), 404

    @app.errorhandler(405)
    def method_not_allowed(error):
        # Mutations are POST-only (CSRF-protected forms). Opening such a URL
        # directly, reloading an old confirmation page or following a stale
        # bookmark lands here.
        return render_template("errors/405.html"), 405

    @app.errorhandler(413)
    def too_large(error):
        max_mb = app.config.get("MAX_UPLOAD_MB", 25)
        return render_template("errors/413.html", max_mb=max_mb), 413

    @app.errorhandler(429)
    def rate_limited(error):
        return render_template("errors/429.html"), 429

    @app.errorhandler(500)
    def internal_error(error):
        db.session.rollback()
        logger.exception("Unhandled server error", exc_info=error)
        return render_template("errors/500.html"), 500


def register_template_helpers(app: Flask) -> None:
    @app.template_filter("filesize")
    def filesize(value) -> str:
        try:
            size = int(value)
        except (TypeError, ValueError):
            return "0 B"
        units = ["B", "KB", "MB", "GB", "TB"]
        amount = float(size)
        for unit in units:
            if amount < 1024 or unit == units[-1]:
                if unit == "B":
                    return f"{int(amount)} B"
                return f"{amount:.1f} {unit}"
            amount /= 1024
        return f"{size} B"

    @app.template_filter("datefmt")
    def datefmt(value, fmt: str = "%b %d, %Y") -> str:
        if not value:
            return "—"
        if isinstance(value, datetime):
            return value.strftime(fmt)
        return value.strftime(fmt)

    @app.template_filter("datetimefmt")
    def datetimefmt(value, fmt: str = "%b %d, %Y · %H:%M") -> str:
        if not value:
            return "—"
        return value.strftime(fmt)

    @app.context_processor
    def inject_globals():
        from app.services.oauth_service import configured_providers

        return {
            "current_year": local_now().year,
            "today": local_today(),
            "oauth_providers": configured_providers(),
        }


def register_security_headers(app: Flask) -> None:
    @app.after_request
    def set_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault(
            "Referrer-Policy", "strict-origin-when-cross-origin"
        )
        if app.config.get("ENABLE_HSTS"):
            response.headers.setdefault(
                "Strict-Transport-Security",
                "max-age=31536000; includeSubDomains",
            )
        return response
