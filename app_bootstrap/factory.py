"""FastAPI application factory.

`app.py` imports this factory and exposes the default app object for uvicorn and
Mangum. Route profiles let tests prove future same-repo HTTP runtime surfaces
without changing the current production default.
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
from app_bootstrap.route_profiles import RouteProfile
from app_bootstrap.routes import include_api_routes
from app_bootstrap.system_routes import include_system_routes
from config.settings import get_settings

logger = StructuredLogger.get_logger(SERVICE_NAME)


def create_app(route_profile: RouteProfile | str = RouteProfile.FULL) -> FastAPI:
    """Create and configure the Business Service FastAPI app."""
    profile = RouteProfile.normalize(route_profile)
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
    include_api_routes(app, route_profile=profile)
    if profile in {RouteProfile.FULL, RouteProfile.CORE}:
        include_system_routes(app)
    return app
