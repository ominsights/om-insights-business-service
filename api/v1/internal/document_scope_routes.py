"""Internal document-scope validation routes for Context Engine."""

from fastapi import APIRouter, Depends
from shared_layer.exceptions import api_handler

from api.v1.internal.dependencies import get_document_scope_validation_service, verify_internal_service_key
from models.documents.scope import DocumentScopeValidationRequest
from services.documents.scope_validation_service import DocumentScopeValidationService

router = APIRouter(
    prefix="/business",
    tags=["document-scope-internal"],
    dependencies=[Depends(verify_internal_service_key)],
)


@router.post(
    "/{business_id}/document-scope/validate",
    summary="Validate document scope",
    description="Internal endpoint called by Context Engine before document evidence planning.",
)
@api_handler()
async def validate_document_scope(
    business_id: str,
    request: DocumentScopeValidationRequest,
    service: DocumentScopeValidationService = Depends(get_document_scope_validation_service),
):
    """Return only document/project scope owned by this business."""
    return {
        "success": True,
        "data": service.validate_scope(
            business_id=business_id,
            document_ids=request.document_ids,
            project_id=request.project_id,
        ),
    }
