"""Business-owner Ask AI session route package.

Session list/detail/sync/delete endpoints are grouped here so future session
features do not bloat the owner package root.

Session routes manage stored conversation state only. Live query execution
belongs in `api.v1.user.query`, while the session service enforces business/user
ownership before returning or mutating conversation data.
"""

from fastapi import APIRouter

from .routes import router as session_router

router = APIRouter()
router.include_router(session_router)

__all__ = ["router"]
