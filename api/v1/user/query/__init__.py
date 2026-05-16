"""Business-owner Ask AI query route package.

Keep query-adjacent HTTP surfaces here as they grow: synchronous query, session
summary proxying, future streaming, and future async query handoff endpoints.
Record-scope helpers live in `services.query.query_proxy_service`, not in route files.

Routes here are the browser-facing shell over Context Engine. They authenticate,
scope, and call `services.query`; they do not assemble prompts, execute tools,
or decide retrieval rules directly.
"""

from fastapi import APIRouter

from .routes import router as query_router

router = APIRouter()
router.include_router(query_router)

__all__ = ["router"]
