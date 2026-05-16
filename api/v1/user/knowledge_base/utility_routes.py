"""Knowledge Base utility routes for business owners.

Keep non-CRUD helpers here so the main `knowledge_base_routes.py` file remains
focused on entry lifecycle operations.
"""

from fastapi import APIRouter, Depends, HTTPException
from shared_layer.exceptions import api_handler

from api.v1.auth.dependencies import get_current_user
from api.v1.user.dependencies import get_knowledge_base_service as get_kb_service
from models.knowledge_base.schemas import StyleExtractionRequest
from services.knowledge_base.knowledge_base_service import KnowledgeBaseService

router = APIRouter(prefix="/businesses", tags=["knowledge-base"])


@router.get(
    "/me/knowledge-base/stats",
    summary="Get KB stats",
    description="Get usage statistics for Knowledge Base entries.",
)
@api_handler()
async def get_kb_stats(
    current_user: dict = Depends(get_current_user),
    service: KnowledgeBaseService = Depends(get_kb_service),
):
    """Get Knowledge Base usage statistics for the current business."""
    business_id = current_user.get("business_id")

    if not business_id:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NO_BUSINESS",
                "message": "You need to register a business first",
            },
        )

    stats = service.get_stats(business_id)
    return {"success": True, "data": stats}


@router.post(
    "/me/knowledge-base/extract-style",
    summary="Extract style rules from document",
    description="Analyze a document and extract reusable style rules as KB entry suggestions.",
)
@api_handler()
async def extract_style(
    request: StyleExtractionRequest,
    current_user: dict = Depends(get_current_user),
    service: KnowledgeBaseService = Depends(get_kb_service),
):
    """Extract style rules from pasted text through the Knowledge Base service."""
    business_id = current_user.get("business_id")

    if not business_id:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NO_BUSINESS",
                "message": "You need to register a business first",
            },
        )

    try:
        result = service.extract_style(
            document_text=request.document_text,
            document_title=request.document_title,
        )
        return {"success": True, "data": result}
    except ValueError as e:
        error_msg = str(e)
        if (
            "timed out" in error_msg
            or "unavailable" in error_msg
            or "returned an error" in error_msg
        ):
            raise HTTPException(
                status_code=502,
                detail={"code": "STYLE_EXTRACTION_FAILED", "message": error_msg},
            )
        raise HTTPException(
            status_code=400, detail={"code": "CONTENT_TOO_SHORT", "message": error_msg}
        )
