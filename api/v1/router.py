"""
API v1 Router.

Combines all v1 API routes:
  /v1/auth/*       — Authentication & user account management
  /v1/businesses/* — User's own business management (authenticated)
  /v1/admin/*      — Admin-only platform management
"""

from fastapi import APIRouter

from api.v1.admin import router as admin_router
from api.v1.auth import router as auth_router
from api.v1.user import router as user_router

api_router = APIRouter(prefix="/v1")

api_router.include_router(auth_router)   # /v1/auth/*
api_router.include_router(user_router)   # /v1/businesses/*
api_router.include_router(admin_router)  # /v1/admin/*
