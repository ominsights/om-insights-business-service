"""
API v1 Package.

Organizes routes by domain with clear separation of concerns:
- auth: User authentication and account management
- user: Tenant owner workspace routes mounted at /v1/businesses, /v1/sessions, and /v1/query
- billing: Business Mode subscription, checkout, usage, and entitlement routes
- platform_admin: Human/operator OmInsights control plane mounted at /v1/admin
- internal: Authenticated service-to-service callbacks, not human admin routes
"""

__all__ = ["api_router"]


def __getattr__(name: str):
    if name == "api_router":
        from .router import api_router

        return api_router
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
