"""API Gateway Lambda entrypoint for the FastAPI/Mangum HTTP surface.

This file intentionally owns only transport adaptation. HTTP behavior remains
in FastAPI routes and services; non-HTTP triggers should use separate files in
this package so their imports, timeouts, and IAM can evolve independently.
"""

from mangum import Mangum

_asgi_handler: Mangum | None = None


def handler(event, context):
    """Handle API Gateway events through the FastAPI app."""
    return _get_asgi_handler()(event, context)


def _get_asgi_handler():
    """Create the ASGI adapter lazily and reuse it across warm HTTP invokes."""
    global _asgi_handler
    if _asgi_handler is None:
        from app import app

        _asgi_handler = Mangum(app)
    return _asgi_handler
