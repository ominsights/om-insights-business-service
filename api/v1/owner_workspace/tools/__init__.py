"""Business-owner tools route package.

System catalog reads, legacy tool toggles, owner tool requests, draft custom
tools, and published custom tools are grouped here because all of them describe
the business tool control plane.

Use this package for "what tools can this business see, request, configure, or
author?" Tool execution stays in MCP. Cross-database MCP catalog reads must stay
behind repository/service boundaries, never inside route handlers.
"""

from fastapi import APIRouter

from .catalog_routes import router as catalog_router
from .config_routes import router as config_router
from .custom_tool_draft_routes import router as custom_tool_draft_router
from .custom_tool_routes import router as custom_tool_router
from .request_routes import router as request_router

router = APIRouter()
router.include_router(config_router)
router.include_router(catalog_router)
router.include_router(request_router)
router.include_router(custom_tool_draft_router)
router.include_router(custom_tool_router)

__all__ = ["router"]
