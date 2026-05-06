"""
API v1 Router.

Combines all v1 API routes:
  /v1/auth/*       — Authentication & user account management
  /v1/businesses/* — User's own business management (authenticated)
  /v1/admin/*      — Admin-only platform management
  /v1/business/{id}/knowledge-base/resolve — Internal KB resolution (Context Engine)
"""

from fastapi import APIRouter

from api.verticals.router import vertical_router
from api.v1.admin import router as admin_router
from api.v1.auth import router as auth_router
from api.v1.business_mode.payment_routes import router as business_mode_payment_router
from api.v1.business_mode.router import router as business_mode_router
from api.v1.business_mode.webhook_routes import router as business_mode_webhook_router
from api.v1.internal_analytics_routes import internal_analytics_router
from api.v1.user import router as user_router
from api.v1.user.dashboard_routes import router as dashboard_router
from api.v1.user.kb_routes import internal_kb_router

api_router=APIRouter(prefix="/v1")

api_router.include_router(auth_router)  # /v1/auth/*
api_router.include_router(dashboard_router)  # /v1/businesses/me/attention
api_router.include_router(user_router)  # /v1/businesses/*
api_router.include_router(business_mode_router)  # /v1/businesses/me/subscription/*
api_router.include_router(business_mode_payment_router)  # /v1/businesses/me/subscription/checkout
api_router.include_router(business_mode_webhook_router)  # /v1/webhooks/razorpay (signature-verified, no JWT)
api_router.include_router(admin_router)  # /v1/admin/*
api_router.include_router(internal_kb_router)  # /v1/business/{id}/knowledge-base/resolve
api_router.include_router(internal_analytics_router)  # /v1/business/{id}/turn-signals
api_router.include_router(vertical_router)  # /v1/businesses/me/verticals/*
