"""Business-owner dashboard route package.

Keep dashboard/attention surfaces separate from account and content resources so
future dashboard widgets do not bloat profile or document route modules.
"""

from fastapi import APIRouter

from .analytics_routes import router as analytics_router
from .attention_routes import router as attention_router

router = APIRouter()
router.include_router(analytics_router)
router.include_router(attention_router)

__all__ = ["router"]
