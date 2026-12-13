from __future__ import annotations

from flask import Blueprint, render_template
from flask_login import current_user, login_required

from app.services.stats_service import dashboard_data

dashboard_bp = Blueprint("dashboard", __name__)


@dashboard_bp.get("/")
@login_required
def index():
    data = dashboard_data(current_user.id)
    return render_template("dashboard/index.html", **data)
