"""The theme switch is client-side, so these tests check the markup and assets
that make it work on every page.
"""

from __future__ import annotations


def test_login_page_ships_the_theme_toggle(client):
    page = client.get("/auth/login")
    assert page.status_code == 200
    assert b"data-theme-toggle" in page.data
    assert b"studyhub-theme" in page.data
    assert b"prefers-color-scheme" in page.data


def test_dashboard_has_the_theme_toggle(auth_client):
    page = auth_client.get("/")
    assert page.status_code == 200
    assert b"data-theme-toggle" in page.data
    assert b"studyhub-theme" in page.data


def test_error_pages_have_the_theme_toggle(client):
    page = client.get("/no-such-page")
    assert page.status_code == 404
    assert b"data-theme-toggle" in page.data


def test_profile_offers_explicit_light_and_dark_choices(auth_client):
    page = auth_client.get("/profile")
    assert page.status_code == 200
    assert b'data-theme-set="light"' in page.data
    assert b'data-theme-set="dark"' in page.data


def test_theme_assets_are_served(client):
    script = client.get("/static/js/app.js")
    assert script.status_code == 200
    assert b"studyhub-theme" in script.data
    assert b"data-theme-toggle" in script.data

    stylesheet = client.get("/static/css/app.css")
    assert stylesheet.status_code == 200
    assert b'[data-bs-theme="dark"]' in stylesheet.data


def test_theme_script_handles_both_controls(client):
    script = client.get("/static/js/app.js")
    assert script.status_code == 200
    assert b"data-theme-set" in script.data
    assert b"studyhub:themechange" in script.data
    assert b'"storage"' in script.data
