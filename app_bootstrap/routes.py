"""Top-level FastAPI route mounting.

Versioned API routers are imported here after app-level middleware and
exception handlers are configured. New HTTP routes should still register through
`api/v1/router.py` or the relevant package router, not directly in this module.
"""

from fastapi import FastAPI


def include_api_routes(app: FastAPI) -> None:
    """Mount versioned API routes after global middleware has been registered."""
    from api.v1.router import api_router

    app.include_router(api_router)
