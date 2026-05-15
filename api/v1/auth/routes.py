"""
Auth router aggregator.

This file is intentionally small: it owns the public `/v1/auth/*` mount and
delegates concrete endpoint groups to route modules with sharper ownership.
Keep URLs stable here when reorganizing auth internals so the UI contract does
not drift during folder cleanup.
"""

from fastapi import APIRouter

from api.v1.auth.account_routes import router as account_router
from api.v1.auth.registration_routes import router as registration_router
from api.v1.auth.session_routes import router as session_router

router = APIRouter(prefix="/auth", tags=["auth"])
router.include_router(registration_router)
router.include_router(session_router)
router.include_router(account_router)

__all__ = ["router"]
