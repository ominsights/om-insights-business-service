"""FastAPI middleware registration.

Global middleware belongs here, not inside feature routes. The order mirrors the
previous app.py behavior and should be changed only with route/import
verification.
"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from shared_layer.logging import DevLoggingMiddleware, LoggingMiddleware

from app_bootstrap.constants import SERVICE_NAME
from app_bootstrap.cors import frontend_cors_origins


def configure_middleware(app: FastAPI, *, settings) -> None:
    """Register global middleware in the required order."""
    app.add_middleware(
        CORSMiddleware,
        allow_origins=frontend_cors_origins(settings),
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS", "PATCH"],
        allow_headers=["*"],
        expose_headers=["*"],
    )
    app.add_middleware(LoggingMiddleware, service=SERVICE_NAME)

    if settings.is_local_development:
        app.add_middleware(DevLoggingMiddleware, service_name=SERVICE_NAME)
