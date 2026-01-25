"""
API v1 Router.

Combines all v1 API routes with clear separation of concerns:

/v1/auth/*       - Authentication & user account management
/v1/businesses/* - User's own business management (authenticated)
/v1/admin/*      - Admin-only platform management
/v1/business/*   - Public/legacy business operations (existing)
/v1/pivot/*      - NEW: Professional Intelligence Tools (pivot)
"""

from fastapi import APIRouter

from api.v1.auth import router as auth_router
from api.v1.admin import router as admin_router
from api.v1.user import router as user_router
from api.v1.enrichment import router as enrichment_router
from api.v1.pivot import router as pivot_router

# Create main v1 router
api_router = APIRouter(prefix="/v1")

# Include sub-routers
api_router.include_router(auth_router)          # /v1/auth/*
api_router.include_router(user_router)          # /v1/businesses/*
api_router.include_router(enrichment_router)    # /v1/businesses/me/enrichment, /v1/businesses/me/go-live
api_router.include_router(admin_router)         # /v1/admin/*
api_router.include_router(pivot_router)         # /v1/pivot/* (NEW)
