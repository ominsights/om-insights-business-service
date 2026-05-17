"""Business-owner account and profile route package.

This package owns the authenticated owner identity lifecycle around business
registration and `/v1/businesses/me` profile reads/writes. Workspace resources,
tools, KB, sessions, and query routes live in sibling packages.

Use this when the route is about "who owns this business and what is the
business profile?" Do not add uploaded-resource, tool, KB, session, or vertical
workflow endpoints here just because they need a business.
"""

from fastapi import APIRouter

from .profile_routes import router as profile_router
from .registration_routes import router as registration_router

router = APIRouter()
router.include_router(registration_router)
router.include_router(profile_router)

__all__ = ["router"]
