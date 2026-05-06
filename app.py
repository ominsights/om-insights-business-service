"""
FastAPI Application — Business Service.

Entry point for both local development (uvicorn) and Lambda (Mangum).
"""

from contextlib import asynccontextmanager
from urllib.parse import urlparse, urlunparse

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from starlette.exceptions import HTTPException as StarletteHTTPException

from config.settings import get_settings
from api.error_sanitizer import (SafeBusinessExceptionHandler, response_from_http_exception,
	response_from_request_validation_error, )
from shared_layer.exceptions import (register_exception_handlers, set_default_handler, )
from shared_layer.logging import StructuredLogger, LoggingMiddleware, DevLoggingMiddleware

logger=StructuredLogger.get_logger("business-service")

# Register business-specific exception → HTTP status mappings
from exceptions import register_business_exceptions

register_business_exceptions()


@asynccontextmanager
async def lifespan(app: FastAPI):
	"""Application lifespan — startup / shutdown."""
	settings=get_settings()
	logger.info("Starting Business Service", environment=settings.environment, service=settings.service_name, )
	yield
	logger.info("Shutting down Business Service")


# ── Create app ────────────────────────────────────────────────────────
settings=get_settings()

app=FastAPI(title="OmInsights Business Service", description="Business registration, verification, and management API",
	version="2.2.0", lifespan=lifespan, docs_url="/docs" if not settings.is_production else None,
	redoc_url="/redoc" if not settings.is_production else None, )

# ── Exception handling ────────────────────────────────────────────────
exception_handler=SafeBusinessExceptionHandler(debug_mode=settings.debug, logger=logger, )
set_default_handler(exception_handler)
register_exception_handlers(app, handler=exception_handler)


@app.exception_handler(StarletteHTTPException)
async def sanitized_http_exception_handler(request: Request, exc: StarletteHTTPException):
	"""Return HTTPException payloads in the sanitized BS error envelope."""
	return response_from_http_exception(exc, request)


@app.exception_handler(RequestValidationError)
async def sanitized_request_validation_handler(request: Request, exc: RequestValidationError):
	"""Return request validation failures without echoing submitted values."""
	return response_from_request_validation_error(exc, request)

# ── Middleware (order matters: first added = last executed) ───────────
# CORS origins: restrict when FRONTEND_URL is set, otherwise allow all.
# API Gateway + WAF provides the actual access control layer in production.
def _frontend_cors_origins() -> list[str]:
	"""Return explicit frontend CORS origins with local loopback aliases."""
	if not settings.frontend_url:
		return ["*"]

	origins=[settings.frontend_url]
	if not settings.is_production:
		parsed=urlparse(settings.frontend_url)
		loopback_alias={"localhost": "127.0.0.1", "127.0.0.1": "localhost"}.get(parsed.hostname or "")
		if loopback_alias:
			netloc=loopback_alias
			if parsed.port:
				netloc=f"{loopback_alias}:{parsed.port}"
			origins.append(urlunparse((parsed.scheme, netloc, "", "", "", "")))
	return list(dict.fromkeys(origins))

_cors_origins=_frontend_cors_origins()

app.add_middleware(CORSMiddleware, allow_origins=_cors_origins, allow_credentials=True,
	allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS", "PATCH"], allow_headers=["*"], expose_headers=["*"], )

app.add_middleware(LoggingMiddleware, service="business-service")

if not settings.is_production:
	app.add_middleware(DevLoggingMiddleware, service_name="business-service")

# ── Routes ────────────────────────────────────────────────────────────
from api.v1.router import api_router

app.include_router(api_router)


@app.get("/.well-known/openid-configuration")
async def openid_configuration():
	from container import get_container
	return get_container().auth_service.get_openid_configuration()


@app.get("/.well-known/jwks.json")
async def jwks():
	from container import get_container
	return get_container().auth_service.get_jwks()


# ── Health / Root ─────────────────────────────────────────────────────
@app.get("/")
async def root():
	return {"service": "business-service", "version": "2.2.0", "status": "running"}


@app.get("/health")
async def health():
	"""Deep health check — verifies MongoDB connectivity."""
	from container import get_container
	
	checks={"status": "healthy", "service": "business-service"}
	try:
		container=get_container()
		container.mongodb.client.admin.command("ping")
	except Exception:
		checks["status"]="unhealthy"
		checks["error"]="Dependency health check failed"
	return checks
