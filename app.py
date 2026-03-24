"""
FastAPI Application for Business Service.

Entry point for both local development and Lambda deployment.
Uses shared_layer for logging, middleware, and centralized exception handling.
"""

import sys

sys.path.insert(0, '..')

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from api.routes import router
from api.v1.router import api_router
from config.settings import get_settings
from shared_layer.logging import StructuredLogger, LoggingMiddleware, DevLoggingMiddleware
from shared_layer.exceptions import (register_exception_handlers, create_exception_handler, set_default_handler, )

# Initialize structured logger
logger=StructuredLogger.get_logger("business-service")

# Import and register business service exceptions
from exceptions import register_business_exceptions

register_business_exceptions()


@asynccontextmanager
async def lifespan(app: FastAPI):
	"""Application lifespan handler."""
	# Startup
	settings=get_settings()
	logger.info("Starting Business Service", environment=settings.environment, service=settings.service_name, )
	
	yield
	
	# Shutdown
	logger.info("Shutting down Business Service")


# Create FastAPI app
settings=get_settings()

app=FastAPI(title="OmInsights Business Service", description="Business registration, verification, and management API",
	version="1.0.0", lifespan=lifespan, docs_url="/docs" if not settings.is_production else None,
	redoc_url="/redoc" if not settings.is_production else None, )

# Create centralized exception handler with debug mode based on environment
exception_handler=create_exception_handler(debug_mode=settings.debug, logger=logger, )

# Set as default handler for @api_handler decorator
set_default_handler(exception_handler)

# Register centralized exception handlers with FastAPI
register_exception_handlers(app, handler=exception_handler)

# Add CORS middleware FIRST (executes last, wrapping all responses)
app.add_middleware(CORSMiddleware, allow_origins=["*"],  # Configure appropriately for production
	allow_credentials=True, allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS", "PATCH"], allow_headers=["*"],
	expose_headers=["*"], )

# Add logging middleware (trace_id injection)
app.add_middleware(LoggingMiddleware)

# Add dev request/response logging (local only — logs full bodies)
if not settings.is_production:
	app.add_middleware(DevLoggingMiddleware, service_name="business-service")

# Include routes
# Legacy business routes (existing functionality)
app.include_router(router)

# New v1 API routes with clear separation
# - /v1/auth/*       - Authentication & user management
# - /v1/businesses/* - User's own business management
# - /v1/admin/*      - Admin-only operations
app.include_router(api_router)


# Root endpoint
@app.get("/")
async def root():
	"""Root endpoint."""
	return {"service": "business-service", "version": "1.0.0", "status": "running", }


# Health check at root level (for ALB/ECS)
@app.get("/health")
async def health():
	"""Deep health check — verifies MongoDB connectivity."""
	from shared_layer.adapters.mongodb_adapter import MongoDBAdapter
	settings=get_settings()
	checks={"status": "healthy", "service": "business-service"}
	try:
		adapter=MongoDBAdapter(mongo_uri=settings.mongodb_uri, db_name=settings.mongodb_database)
		adapter.client.admin.command("ping")
		checks["mongodb"]="connected"
	except Exception as e:
		checks["status"]="unhealthy"
		checks["mongodb"]=f"error: {str(e)[:100]}"
		from fastapi.responses import JSONResponse
		return JSONResponse(status_code=503, content=checks)
	return checks


if __name__=="__main__":
	import uvicorn
	
	uvicorn.run("app:app", host="0.0.0.0", port=8005, reload=not settings.is_production, )