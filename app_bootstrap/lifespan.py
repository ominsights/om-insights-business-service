"""FastAPI lifespan hooks.

Startup/shutdown stays intentionally light for Lambda cold starts. Do not add
network warmups or background workers here unless the deployment contract has
explicitly changed.
"""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from shared_layer.logging import StructuredLogger

from app_bootstrap.constants import SERVICE_NAME
from config.settings import get_settings

logger = StructuredLogger.get_logger(SERVICE_NAME)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Log application startup and shutdown without eagerly opening dependencies."""
    settings = get_settings()
    logger.info(
        "Starting Business Service",
        environment=settings.environment,
        service=settings.service_name,
    )
    yield
    logger.info("Shutting down Business Service")
