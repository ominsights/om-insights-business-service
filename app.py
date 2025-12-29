"""
FastAPI Application for Business Service.

Entry point for both local development and Lambda deployment.
Uses shared_layer for logging and middleware.
"""

import sys

sys.path.insert(0, '..')

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from api.routes import router
from config.settings import get_settings
from shared_layer.logging import StructuredLogger, LoggingMiddleware

# Initialize structured logger
logger = StructuredLogger.get_logger("business-service")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan handler."""
    # Startup
    settings = get_settings()
    logger.info("Starting Business Service", environment=settings.environment, service=settings.service_name, )

    yield

    # Shutdown
    logger.info("Shutting down Business Service")


# Create FastAPI app
app = FastAPI(title="OmInsights Business Service",
    description="Business registration, verification, and management API", version="1.0.0", lifespan=lifespan,
    docs_url="/docs" if not get_settings().is_production else None,
    redoc_url="/redoc" if not get_settings().is_production else None, )

# Add logging middleware (trace_id injection)
app.add_middleware(LoggingMiddleware)

# Add CORS middleware
app.add_middleware(CORSMiddleware, allow_origins=["*"],  # Configure appropriately for production
    allow_credentials=True, allow_methods=["*"], allow_headers=["*"], )


# Global exception handler
@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    """Handle uncaught exceptions."""
    logger.error("Unhandled exception", exc_info=exc, path=str(request.url.path), method=request.method, )

    return JSONResponse(status_code=500,
        content={"error": "internal_server_error", "message": "An unexpected error occurred", }, )


# Include routes
app.include_router(router)


# Root endpoint
@app.get("/")
async def root():
    """Root endpoint."""
    return {"service": "business-service", "version": "1.0.0", "status": "running", }


# Health check at root level (for ALB/ECS)
@app.get("/health")
async def health():
    """Health check endpoint."""
    return {"status": "healthy"}


if __name__ == "__main__":
    import uvicorn

    settings = get_settings()
    uvicorn.run("app:app", host="0.0.0.0", port=8001, reload=not settings.is_production, )
