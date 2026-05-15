"""CORS origin resolution for the Business Service FastAPI app.

Production must be explicit and restrictive. Local development is allowed to
add loopback aliases so the same `FRONTEND_URL` works from localhost and
127.0.0.1 without weakening deployed environments.
"""

from urllib.parse import urlparse, urlunparse


def frontend_cors_origins(settings) -> list[str]:
    """Return allowed origins for the current environment."""
    if not settings.frontend_url:
        return ["*"] if settings.is_local_development else []

    origins = [settings.frontend_url]
    if not settings.is_production:
        parsed = urlparse(settings.frontend_url)
        loopback_alias = {"localhost": "127.0.0.1", "127.0.0.1": "localhost"}.get(
            parsed.hostname or ""
        )
        if loopback_alias:
            netloc = loopback_alias
            if parsed.port:
                netloc = f"{loopback_alias}:{parsed.port}"
            origins.append(urlunparse((parsed.scheme, netloc, "", "", "", "")))
    return list(dict.fromkeys(origins))
