"""Business-owner API package router.

This package is the owner-workspace mount point for `/v1/businesses/*`,
`/v1/sessions*`, and `/v1/query*`. The root intentionally mounts only
sub-package routers; concrete route files live under named feature folders so
future agents can find the right edit location quickly.

Mental model:
- `account`: the business owner's profile and business registration.
- `dashboard`: owner overview and cross-vertical attention cards.
- `documents`: projects, uploaded documents, storage usage, and FP handoff.
- `knowledge_base`: owner-curated context entries used by CE.
- `tools`: tool config, catalog reads, requests, and custom-tool authoring.
- `chat_sessions`: stored Ask AI conversations.
- `ask_ai`: live Ask AI proxy and query-adjacent surfaces.

Routes here must derive `business_id` from the authenticated user, not the
browser payload.
"""

from fastapi import APIRouter

from .account import router as account_router
from .ask_ai import router as ask_ai_router
from .chat_sessions import router as chat_sessions_router
from .dashboard import router as dashboard_router
from .documents import router as documents_router
from .knowledge_base import router as knowledge_base_router
from .tools import router as tools_router

router = APIRouter()
router.include_router(account_router)
router.include_router(dashboard_router)
router.include_router(documents_router)
router.include_router(tools_router)
router.include_router(knowledge_base_router)
router.include_router(chat_sessions_router)
router.include_router(ask_ai_router)

__all__ = ["router"]
