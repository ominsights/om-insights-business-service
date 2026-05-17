"""Business-owner Knowledge Base route package.

Static utility endpoints are mounted before entry-id routes so paths like
`/knowledge-base/stats` cannot be captured by `/knowledge-base/{entry_id}`.

KB entries are owner-written context for CE, not uploaded document chunks. Put
entry lifecycle and KB utility routes here; document parsing and legal matter
knowledge stay in their owning packages.
"""

from fastapi import APIRouter

from .entry_routes import user_kb_router as entry_router
from .utility_routes import router as utility_router

router = APIRouter()
router.include_router(utility_router)
router.include_router(entry_router)

__all__ = ["router"]
