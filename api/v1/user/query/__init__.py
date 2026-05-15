"""Business-owner Ask AI query route package.

Keep query-adjacent HTTP surfaces here as they grow: synchronous query, session
summary proxying, future streaming, and future async query handoff endpoints.
Record-scope helpers live in `services.query_proxy_service`, not in route files.
"""

from fastapi import APIRouter

from .routes import router as query_router

router = APIRouter()
router.include_router(query_router)

__all__ = ["router"]
