"""Business-owner document workspace route package.

Documents, projects, and storage usage are mounted together because they share
the uploaded-workspace resource model. Parsing and indexing remain owned by File
Processing and are triggered through services.

Think of these routes as the metadata and handoff counter: Business Service owns
document/project records and storage location; File Processing owns parsing,
chunking, embeddings, and corpus state.
"""

from fastapi import APIRouter

from .document_routes import router as document_router
from .project_routes import router as project_router
from .storage_routes import router as storage_router

router = APIRouter()
router.include_router(document_router)
router.include_router(project_router)
router.include_router(storage_router)

__all__ = ["router"]
