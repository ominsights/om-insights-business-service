"""Business-owner Ask AI route package.

Keep query-adjacent HTTP surfaces here as they grow: synchronous query, session
summary proxying, future streaming, and future async query handoff endpoints.
Record-scope helpers live in `services.ask_ai.ask_ai_proxy_service`, not in route files.

Routes here are the browser-facing shell over Context Engine. They authenticate,
scope, and call `services.ask_ai`; they do not assemble prompts, execute tools,
or decide retrieval rules directly.
"""

from fastapi import APIRouter

from .routes import router as ask_ai_routes

router = APIRouter()
router.include_router(ask_ai_routes)

__all__ = ["router"]
