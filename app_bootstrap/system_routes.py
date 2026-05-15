"""Root, health, and well-known system routes.

These routes are intentionally non-versioned because platform probes and auth
discovery clients call them outside the `/v1` product API. Keep them thin and
sanitized; real business behavior belongs behind versioned routers.
"""

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from app_bootstrap.constants import APP_VERSION, SERVICE_NAME


def include_system_routes(app: FastAPI) -> None:
    """Register non-versioned system routes."""

    @app.get("/.well-known/openid-configuration")
    async def openid_configuration():
        """Return OIDC discovery metadata from the auth service."""
        from container import get_container

        return get_container().auth_service.get_openid_configuration()

    @app.get("/.well-known/jwks.json")
    async def jwks():
        """Return the public JWKS used by token consumers."""
        from container import get_container

        return get_container().auth_service.get_jwks()

    @app.get("/")
    async def root():
        """Return minimal service metadata for humans and smoke checks."""
        return {"service": SERVICE_NAME, "version": APP_VERSION, "status": "running"}

    @app.get("/health")
    async def health():
        """Shallow liveness check for load balancers and API Gateway routes."""
        return {"status": "healthy", "service": SERVICE_NAME, "version": APP_VERSION}

    @app.get("/health/ready")
    async def readiness():
        """Deep readiness check - verifies required dependency connectivity."""
        from container import get_container

        checks = {
            "status": "healthy",
            "service": SERVICE_NAME,
            "version": APP_VERSION,
            "checks": {"mongodb": "healthy"},
        }
        try:
            container = get_container()
            container.mongodb.client.admin.command("ping")
        except Exception:
            checks["status"] = "unhealthy"
            checks["checks"]["mongodb"] = "unhealthy"
            checks["error"] = "Dependency health check failed"
            return JSONResponse(status_code=503, content=checks)
        return checks
