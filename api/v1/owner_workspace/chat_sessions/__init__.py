"""Business-owner Ask AI session route package.

Session list/detail/rename/delete endpoints are grouped here so future session
features do not bloat the owner package root.

Session routes manage stored conversation state only. Live Ask AI execution
belongs in `api.v1.owner_workspace.ask_ai`, while the session service enforces
business/user ownership before returning or mutating conversation data.
"""

from fastapi import APIRouter

from .routes import router as chat_session_routes

router = APIRouter()
router.include_router(chat_session_routes)

__all__ = ["router"]
