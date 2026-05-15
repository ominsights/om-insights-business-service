"""FastAPI application factory.

`app.py` imports this factory and exposes the concrete app object for uvicorn
and Mangum. The factory keeps construction readable while preserving exactly one
FastAPI app for the service.
"""

from fastapi import FastAPI
from shared_layer.logging import StructuredLogger

from app_bootstrap.constants import (
    APP_DESCRIPTION,
    APP_TITLE,
    APP_VERSION,
    SERVICE_NAME,
)
from app_bootstrap.exceptions import configure_exception_handlers
from app_bootstrap.lifespan import lifespan
from app_bootstrap.middleware import configure_middleware
from app_bootstrap.routes import include_api_routes
from app_bootstrap.system_routes import include_system_routes
from config.settings import get_settings

logger = StructuredLogger.get_logger(SERVICE_NAME)


def create_app() -> FastAPI:
    """Create and configure the Business Service FastAPI app."""
    settings = get_settings()
    app = FastAPI(
        title=APP_TITLE,
        description=APP_DESCRIPTION,
        version=APP_VERSION,
        lifespan=lifespan,
        docs_url="/docs" if not settings.is_production else None,
        redoc_url="/redoc" if not settings.is_production else None,
    )
    configure_exception_handlers(app, settings=settings, logger=logger)
    configure_middleware(app, settings=settings)
    include_api_routes(app)
    include_system_routes(app)
    return app
