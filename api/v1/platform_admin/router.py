"""Router aggregator for the internal OmInsights platform-admin surface."""

from fastapi import APIRouter

from api.v1.platform_admin.business_routes import router as business_router
from api.v1.platform_admin.support_routes import router as support_router
from api.v1.platform_admin.user_routes import router as user_router

router = APIRouter()
router.include_router(support_router)
router.include_router(business_router)
router.include_router(user_router)

__all__ = ["router"]
