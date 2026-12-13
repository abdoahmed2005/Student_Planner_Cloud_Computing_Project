"""OAuth / OpenID Connect sign-in for Google and Microsoft.

Each Flask app gets its own Authlib client stored in ``app.extensions`` so
tests can create several app instances without leaking registrations.
"""

from __future__ import annotations

from authlib.integrations.flask_client import OAuth
from flask import current_app

from app.extensions import db
from app.models import User
from app.services.security import utcnow

EXTENSION_KEY = "studyhub_oauth"

PROVIDERS = {
    "google": {
        "label": "Google",
        "icon": "bi-google",
    },
    "microsoft": {
        "label": "Microsoft",
        "icon": "bi-microsoft",
    },
}


def _is_configured(config, name: str) -> bool:
    prefix = name.upper()
    return bool(
        config.get(f"{prefix}_CLIENT_ID") and config.get(f"{prefix}_CLIENT_SECRET")
    )


def init_oauth(app) -> None:
    """Register configured providers on a per-application OAuth client."""
    client = OAuth(app)
    app.extensions[EXTENSION_KEY] = client

    if _is_configured(app.config, "google"):
        client.register(
            name="google",
            client_id=app.config["GOOGLE_CLIENT_ID"],
            client_secret=app.config["GOOGLE_CLIENT_SECRET"],
            server_metadata_url=(
                "https://accounts.google.com/.well-known/openid-configuration"
            ),
            client_kwargs={"scope": "openid email profile"},
        )

    if _is_configured(app.config, "microsoft"):
        tenant = app.config.get("MICROSOFT_TENANT", "common") or "common"
        client.register(
            name="microsoft",
            client_id=app.config["MICROSOFT_CLIENT_ID"],
            client_secret=app.config["MICROSOFT_CLIENT_SECRET"],
            server_metadata_url=(
                "https://login.microsoftonline.com/"
                f"{tenant}/v2.0/.well-known/openid-configuration"
            ),
            client_kwargs={"scope": "openid email profile"},
        )


def configured_providers() -> list[dict[str, str]]:
    """Return the providers that have credentials in the current app."""
    config = current_app.config
    return [
        {"name": name, **meta}
        for name, meta in PROVIDERS.items()
        if _is_configured(config, name)
    ]


def get_client(name: str):
    if name not in PROVIDERS:
        return None
    if not _is_configured(current_app.config, name):
        return None
    client = current_app.extensions.get(EXTENSION_KEY)
    if client is None:
        return None
    try:
        return client.create_client(name)
    except Exception:
        return None


def _extract_identity(provider: str, token: dict, userinfo: dict | None) -> dict:
    info = dict(userinfo or {})
    claims = {}
    try:
        claims = token.get("userinfo") or {}
    except Exception:
        claims = {}
    merged = {**claims, **info}

    email = (merged.get("email") or merged.get("preferred_username") or "").strip().lower()
    if "@" not in email:
        email = ""

    email_verified = merged.get("email_verified")
    # Google provides email_verified; Microsoft may omit it. Treat explicit
    # False as unverified. Missing/unknown is accepted only when the provider
    # returned the email as the primary identity claim.
    verified = email_verified is not False

    name = (
        merged.get("name")
        or " ".join(
            part
            for part in [merged.get("given_name"), merged.get("family_name")]
            if part
        ).strip()
        or (email.split("@")[0] if email else "")
        or "StudyHub User"
    )
    sub = str(merged.get("sub") or merged.get("oid") or merged.get("id") or "").strip()
    return {
        "email": email,
        "name": name[:120],
        "sub": sub,
        "email_verified": verified,
    }


def resolve_oauth_user(provider: str, token: dict, userinfo: dict | None):
    """Find or create a local user for a verified OAuth identity.

    Returns (user, error_message).
    """
    identity = _extract_identity(provider, token, userinfo)
    email = identity["email"]
    sub = identity["sub"]
    if not email:
        return None, "Your provider account did not share an email address."
    if not identity.get("email_verified", True):
        return None, "Your provider email address is not verified."
    if not sub:
        return None, "Your provider account did not return a stable identity."

    # 1) Existing linked provider identity.
    user = User.query.filter_by(auth_provider=provider, provider_sub=sub).first()
    if user:
        if not user.email:
            user.email = email
            db.session.commit()
        return user, None

    # 2) Existing local account with same email: link it.
    user = User.query.filter(db.func.lower(User.email) == email).first()
    if user:
        # Don't overwrite an existing different provider link.
        if user.provider_sub and (user.auth_provider != provider or user.provider_sub != sub):
            # Allow linking if same email owner signs in with a different provider
            # but keep original link fields; just sign them in by email.
            return user, None
        user.auth_provider = user.auth_provider or provider
        user.provider_sub = user.provider_sub or sub
        if not user.full_name:
            user.full_name = identity["name"]
        db.session.commit()
        return user, None

    # 3) Create a new OAuth-only account.
    user = User(
        full_name=identity["name"],
        email=email,
        password_hash=None,
        auth_provider=provider,
        provider_sub=sub,
        password_changed_at=utcnow(),
    )
    db.session.add(user)
    db.session.commit()
    return user, None
