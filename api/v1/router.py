"""
API v1 Router.

Combines all v1 API routes:
  /v1/auth/*       — Authentication & user account management
  /v1/businesses/* — User's own business management (authenticated)
  /v1/admin/*      — Internal OmInsights platform-admin operations
  /v1/business/{id}/knowledge-base/resolve — Internal KB resolution (Context Engine)
  /v1/business/{id}/document-scope/validate — Internal document-scope validation (Context Engine)
  /v1/business/{id}/learning-observations — Internal observe-only CE learning candidates
"""

from fastapi import APIRouter

from api.v1.auth import router as auth_router
from api.v1.billing.payment_routes import router as billing_entitlements_payment_router
from api.v1.billing.subscription_routes import router as billing_entitlements_router
from api.v1.billing.webhook_routes import router as billing_entitlements_webhook_router
from api.v1.internal.document_scope_routes import router as internal_document_scope_router
from api.v1.internal.knowledge_base_routes import router as internal_kb_router
from api.v1.internal.learning_observation_routes import router as internal_learning_observation_router
from api.v1.owner_workspace import router as owner_workspace_router
from api.v1.platform_admin import router as platform_admin_router
from api.verticals.router import vertical_router

api_router = APIRouter(prefix="/v1")

api_router.include_router(auth_router)  # /v1/auth/*
api_router.include_router(owner_workspace_router)  # /v1/businesses/* and /v1/query/*
api_router.include_router(billing_entitlements_router)  # /v1/businesses/me/subscription/*
api_router.include_router(billing_entitlements_payment_router)  # /v1/businesses/me/subscription/checkout
api_router.include_router(billing_entitlements_webhook_router)  # /v1/webhooks/razorpay (signature-verified, no JWT)
api_router.include_router(platform_admin_router)  # /v1/admin/*
api_router.include_router(internal_kb_router)  # /v1/business/{id}/knowledge-base/*
api_router.include_router(internal_document_scope_router)  # /v1/business/{id}/document-scope/*
api_router.include_router(internal_learning_observation_router)  # /v1/business/{id}/learning-observations
api_router.include_router(vertical_router)  # /v1/businesses/me/verticals/*
