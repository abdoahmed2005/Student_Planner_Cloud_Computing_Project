from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import select

from app.extensions import db
from app.models import User
from tests.conftest import create_course, create_task


def test_all_authenticated_pages_render(auth_client):
    user = db.session.scalar(select(User))
    course = create_course(user.id)
    create_task(
        user.id,
        course.id,
        "Rendered task",
        date.today() + timedelta(days=1),
    )

    for path in ("/", "/courses/", "/tasks/", "/materials/", "/calendar", "/profile"):
        response = auth_client.get(path)
        assert response.status_code == 200, path
        assert b"</html>" in response.data, path


def test_task_focus_deep_link_renders(auth_client):
    user = db.session.scalar(select(User))
    course = create_course(user.id)
    task = create_task(user.id, course.id, "Deep link task", date.today())

    response = auth_client.get(f"/tasks/?focus={task.id}")
    assert response.status_code == 200
    assert b"Deep link task" in response.data
    assert b"taskEditModal" in response.data


def test_auth_pages_render_for_anonymous(client):
    for path in ("/auth/login", "/auth/register"):
        response = client.get(path)
        assert response.status_code == 200
        assert b"</html>" in response.data


def test_unknown_route_returns_styled_404(client):
    response = client.get("/this-does-not-exist")
    assert response.status_code == 404
    assert b"404" in response.data
