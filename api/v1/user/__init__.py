"""
User API Package.

User-specific endpoints for business owners to manage their own business.
"""

from fastapi import APIRouter

from .kb_routes import user_kb_router
from .query_routes import router as query_router
from .routes import router as business_router
from .session_routes import router as session_router

# Combine routers
router=APIRouter()
router.include_router(business_router)
router.include_router(session_router)
router.include_router(user_kb_router)
router.include_router(query_router)

__all__=["router"]