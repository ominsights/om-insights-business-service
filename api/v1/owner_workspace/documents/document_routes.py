"""Business-owner document routes.

These routes own upload/list/search/read/delete for document metadata and raw
storage handoff. Parsing, chunk cleanup, and processing trigger details stay in
services/adapters.
"""

from typing import Optional

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    UploadFile,
    status,
)
from shared_layer.exceptions import api_handler
from shared_layer.logging import StructuredLogger

from api.v1.auth.dependencies import get_current_user
from api.v1.billing.dependencies import (
    BillingScope,
    check_entitlement,
    record_entitled_usage,
)
from api.v1.owner_workspace.dependencies import (
    get_document_processing_trigger_service,
    get_document_service,
    get_project_service,
)
from config.settings import get_settings
from models.billing_entitlements.enums import ActionKey
from services.common.document_uploads import DocumentUploadError
from services.documents.document_service import DocumentDeletionCleanupError, DocumentService
from services.documents.processing_trigger import DocumentProcessingTriggerService
from services.documents.project_service import ProjectService

logger = StructuredLogger.get_logger("business-service")
router = APIRouter(prefix="/businesses", tags=["business-documents"])


@router.post(
    "/me/documents",
    status_code=status.HTTP_201_CREATED,
    summary="Upload document",
    description="Upload a document for RAG processing. Supported: PDF, DOCX, TXT.",
)
@api_handler()
async def upload_document(
    file: UploadFile = File(...),
    project_id: Optional[str] = Form(None),
    current_user: dict = Depends(get_current_user),
    service: DocumentService = Depends(get_document_service),
    project_service: ProjectService = Depends(get_project_service),
    processing_trigger: DocumentProcessingTriggerService = Depends(get_document_processing_trigger_service),
):
    """Upload a document for the current business and trigger processing."""
    business_id = current_user.get("business_id")
    if not business_id:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NO_BUSINESS",
                "message": "You need to register a business first",
            },
        )

    if not project_id:
        default_id = project_service.get_default_project_id(business_id)
        if not default_id:
            default_id = project_service.create_default_project(business_id)["project_id"]
        project_id = default_id

    allowed_types = [
        "application/pdf",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "text/plain",
    ]
    allowed_extensions = [".pdf", ".docx", ".txt"]
    filename = file.filename or "document"
    file_ext = "." + filename.split(".")[-1].lower() if "." in filename else ""

    if file.content_type not in allowed_types and file_ext not in allowed_extensions:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "INVALID_FILE_TYPE",
                "message": "Only PDF, DOCX, and TXT files are supported",
            },
        )

    content = await file.read()
    if len(content) == 0 or (file_ext == ".txt" and not content.strip()):
        raise HTTPException(
            status_code=400,
            detail={"code": "EMPTY_FILE", "message": "Uploaded file is empty"},
        )

    max_size_mb = get_settings().max_file_size_mb
    if len(content) > max_size_mb * 1024 * 1024:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "FILE_TOO_LARGE",
                "message": f"File size exceeds {max_size_mb}MB limit",
            },
        )

    billing_scope = BillingScope.from_user(current_user, business_id=business_id)
    check_entitlement(
        action_key=ActionKey.UPLOAD_DOCUMENT.value,
        scope=billing_scope,
        metadata={"upload_size_bytes": len(content)},
    )

    try:
        result = service.upload_document(
            business_id=business_id,
            filename=filename,
            content=content,
            mime_type=file.content_type or "application/octet-stream",
            project_id=project_id,
        )
    except DocumentUploadError as exc:
        raise HTTPException(status_code=400, detail=exc.to_error())
    except Exception as exc:
        logger.error(
            "Document storage/metadata creation failed",
            user_id=current_user.get("sub"),
            business_id=business_id,
            filename=filename,
            error=str(exc),
        )
        raise HTTPException(
            status_code=500,
            detail={"code": "UPLOAD_FAILED", "message": "Failed to upload document"},
        )

    replay_status = str(result.get("status") or "").lower()
    should_trigger_processing = (
        not result.get("idempotent_replay")
        or replay_status in {"", "uploaded", "failed"}
    )

    if result.get("idempotent_replay") and not should_trigger_processing:
        return {
            "success": True,
            "message": "Document upload already received. Processing is in progress.",
            "data": result,
        }

    try:
        if not service.mark_processing_started(result["document_id"], business_id):
            raise RuntimeError("document processing state could not be marked")
        processing_trigger.trigger_document_processing(
            {
                "document_id": result["document_id"],
                "user_id": current_user.get("sub"),
                "business_id": business_id,
                "filename": filename,
                "mime_type": file.content_type or "application/octet-stream",
                "storage_key": result["storage_key"],
                "file_size": len(content),
                "vertical": current_user.get("vertical", "all"),
            }
        )
        result["status"] = "processing"
    except Exception as exc:
        logger.error(
            "Document processing trigger failed",
            user_id=current_user.get("sub"),
            business_id=business_id,
            document_id=result["document_id"],
            filename=filename,
            error=str(exc),
        )
        try:
            if not result.get("idempotent_replay"):
                service.delete_document(result["document_id"], business_id)
        except Exception as cleanup_error:
            logger.error(
                "Document cleanup after trigger failure failed",
                user_id=current_user.get("sub"),
                business_id=business_id,
                document_id=result["document_id"],
                error=str(cleanup_error),
            )
        raise HTTPException(
            status_code=500,
            detail={
                "code": "PROCESSING_TRIGGER_FAILED",
                "message": "Document uploaded but processing could not be started",
            },
        )

    if not result.get("idempotent_replay"):
        try:
            record_entitled_usage(
                action_key=ActionKey.UPLOAD_DOCUMENT.value,
                scope=billing_scope,
                metadata={
                    "upload_size_bytes": len(content),
                    "document_id": result["document_id"],
                },
            )
        except Exception as exc:
            logger.error(
                "Document upload usage recording failed",
                user_id=current_user.get("sub"),
                business_id=business_id,
                document_id=result["document_id"],
                error=str(exc),
            )

    return {
        "success": True,
        "message": (
            "Document upload already received. Processing restarted."
            if result.get("idempotent_replay")
            else "Document uploaded successfully. Processing started."
        ),
        "data": result,
    }


@router.get(
    "/me/documents",
    summary="List documents",
    description="List all documents for the current business.",
)
@api_handler()
async def list_documents(
    page: int = 1,
    page_size: int = 20,
    current_user: dict = Depends(get_current_user),
    service: DocumentService = Depends(get_document_service),
):
    """List documents for current business."""
    business_id = current_user.get("business_id")
    if not business_id:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NO_BUSINESS",
                "message": "You need to register a business first",
            },
        )
    return {
        "success": True,
        "data": service.list_documents(business_id=business_id, page=page, page_size=min(page_size, 50)),
    }


@router.get(
    "/me/documents/search",
    summary="Search documents by filename",
    description="Search uploaded documents by filename across all projects.",
)
@api_handler()
async def search_documents(
    q: str = Query(..., min_length=2, description="Search query (min 2 chars)"),
    current_user: dict = Depends(get_current_user),
    service: DocumentService = Depends(get_document_service),
):
    """Search documents by filename for the current business."""
    business_id = current_user.get("business_id")
    if not business_id:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NO_BUSINESS",
                "message": "You need to register a business first",
            },
        )
    return {
        "success": True,
        "data": service.search_documents(business_id=business_id, query=q),
    }


@router.get(
    "/me/documents/{document_id}",
    summary="Get document",
    description="Get details of a specific document.",
)
@api_handler()
async def get_document(
    document_id: str,
    current_user: dict = Depends(get_current_user),
    service: DocumentService = Depends(get_document_service),
):
    """Get document details."""
    business_id = current_user.get("business_id")
    if not business_id:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NO_BUSINESS",
                "message": "You need to register a business first",
            },
        )
    doc = service.get_document(document_id, business_id)
    if not doc:
        raise HTTPException(
            status_code=404,
            detail={"code": "NOT_FOUND", "message": "Document not found"},
        )
    return {"success": True, "data": doc}


@router.get(
    "/me/documents/{document_id}/parsed",
    summary="Get parsed document content",
    description="Get the markdown content of a parsed document.",
)
@api_handler()
async def get_parsed_document(
    document_id: str,
    current_user: dict = Depends(get_current_user),
    service: DocumentService = Depends(get_document_service),
):
    """Get parsed markdown content."""
    business_id = current_user.get("business_id")
    if not business_id:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NO_BUSINESS",
                "message": "You need to register a business first",
            },
        )
    content = service.get_parsed_content(document_id, business_id)
    if content is None:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NOT_FOUND",
                "message": "Parsed content not found or still processing",
            },
        )
    return {"success": True, "data": {"content": content}}


@router.delete(
    "/me/documents/{document_id}",
    summary="Delete document",
    description="Delete a document.",
)
@api_handler()
async def delete_document(
    document_id: str,
    current_user: dict = Depends(get_current_user),
    service: DocumentService = Depends(get_document_service),
):
    """Delete a document and fail closed if cleanup cannot be guaranteed."""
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
        deleted = service.delete_document(document_id, business_id)
    except DocumentDeletionCleanupError as exc:
        logger.error(
            "Document delete failed closed during cleanup",
            user_id=current_user.get("sub"),
            business_id=business_id,
            document_id=document_id,
            error=str(exc),
        )
        raise HTTPException(
            status_code=500,
            detail={
                "code": "DELETE_CLEANUP_FAILED",
                "message": "Document could not be fully deleted. Please retry or contact support.",
            },
        )
    if not deleted:
        raise HTTPException(
            status_code=404,
            detail={"code": "NOT_FOUND", "message": "Document not found"},
        )
    logger.info(
        "Document deleted",
        user_id=current_user.get("sub"),
        business_id=business_id,
        document_id=document_id,
    )
    return {"success": True, "message": "Document deleted"}
