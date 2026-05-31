"""Top-level FastAPI route mounting.

Versioned API routers are imported here after app-level middleware and
exception handlers are configured. New HTTP routes should still register through
`api/v1/router.py` or the relevant package router, not directly in this module.
"""

from fastapi import APIRouter, FastAPI

from app_bootstrap.route_profiles import RouteProfile


def include_api_routes(app: FastAPI, *, route_profile: RouteProfile | str = RouteProfile.FULL) -> None:
    """Mount versioned API routes after global middleware has been registered."""
    app.include_router(v1_router_for_profile(route_profile))


def v1_router_for_profile(route_profile: RouteProfile | str) -> APIRouter:
    """Return the `/v1` router matching a future HTTP runtime profile."""
    profile = RouteProfile.normalize(route_profile)
    if profile == RouteProfile.FULL:
        return _full_v1_router()
    if profile == RouteProfile.CORE:
        return _core_v1_router()
    if profile == RouteProfile.QUERY:
        return _query_v1_router()
    if profile == RouteProfile.LEGAL:
        return _legal_v1_router()
    raise ValueError(f"Unsupported route profile: {route_profile}")


def _full_v1_router() -> APIRouter:
    """Return today's complete `/v1` API router."""
    from api.v1.router import api_router

    return api_router


def _core_v1_router() -> APIRouter:
    """Build the future core HTTP profile without Query or Legal routes."""
    from api.v1.auth import router as auth_router
    from api.v1.billing.payment_routes import router as billing_entitlements_payment_router
    from api.v1.billing.subscription_routes import router as billing_entitlements_router
    from api.v1.billing.webhook_routes import router as billing_entitlements_webhook_router
    from api.v1.internal.document_scope_routes import router as internal_document_scope_router
    from api.v1.internal.knowledge_base_routes import router as internal_kb_router
    from api.v1.internal.learning_observation_routes import router as internal_learning_observation_router
    from api.v1.owner_workspace.account import router as account_router
    from api.v1.owner_workspace.dashboard import router as dashboard_router
    from api.v1.owner_workspace.documents import router as documents_router
    from api.v1.owner_workspace.knowledge_base import router as knowledge_base_router
    from api.v1.owner_workspace.tools import router as tools_router
    from api.v1.platform_admin import router as platform_admin_router

    api_router = APIRouter(prefix="/v1")
    api_router.include_router(auth_router)
    api_router.include_router(account_router)
    api_router.include_router(dashboard_router)
    api_router.include_router(documents_router)
    api_router.include_router(tools_router)
    api_router.include_router(knowledge_base_router)
    api_router.include_router(billing_entitlements_router)
    api_router.include_router(billing_entitlements_payment_router)
    api_router.include_router(billing_entitlements_webhook_router)
    api_router.include_router(platform_admin_router)
    api_router.include_router(internal_kb_router)
    api_router.include_router(internal_document_scope_router)
    api_router.include_router(internal_learning_observation_router)
    return api_router


def _query_v1_router() -> APIRouter:
    """Build the future Query HTTP profile."""
    from api.v1.owner_workspace.ask_ai import router as ask_ai_router
    from api.v1.owner_workspace.chat_sessions import router as chat_sessions_router

    api_router = APIRouter(prefix="/v1")
    api_router.include_router(chat_sessions_router)
    api_router.include_router(ask_ai_router)
    return api_router


def _legal_v1_router() -> APIRouter:
    """Build the future Legal HTTP profile."""
    from api.verticals.legal.router import router as legal_router

    api_router = APIRouter(prefix="/v1")
    api_router.include_router(
        legal_router,
        prefix="/businesses/me/verticals/legal",
        tags=["vertical:legal"],
    )
    return api_router
