"""FastAPI exception-boundary registration.

This module is the single HTTP sanitization boundary for the FastAPI app. Keep
domain exception registration and Starlette/Pydantic fallback handlers here so
routes do not grow their own ad hoc error formatting.
"""

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from shared_layer.exceptions import register_exception_handlers, set_default_handler
from starlette.exceptions import HTTPException as StarletteHTTPException

from app_bootstrap.error_sanitizer import (
    SafeBusinessExceptionHandler,
    response_from_http_exception,
    response_from_request_validation_error,
)
from exceptions import register_business_exceptions


def configure_exception_handlers(app: FastAPI, *, settings, logger) -> None:
    """Register sanitized business exception handling for the FastAPI app."""
    register_business_exceptions()
    exception_handler = SafeBusinessExceptionHandler(
        debug_mode=settings.debug, logger=logger
    )
    set_default_handler(exception_handler)
    register_exception_handlers(app, handler=exception_handler)

    @app.exception_handler(StarletteHTTPException)
    async def sanitized_http_exception_handler(
        request: Request, exc: StarletteHTTPException
    ):
        """Return HTTPException payloads in the sanitized BS error envelope."""
        return response_from_http_exception(exc, request)

    @app.exception_handler(RequestValidationError)
    async def sanitized_request_validation_handler(
        request: Request, exc: RequestValidationError
    ):
        """Return request validation failures without echoing submitted values."""
        return response_from_request_validation_error(exc, request)
