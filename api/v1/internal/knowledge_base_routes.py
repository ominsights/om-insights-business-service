"""Internal Knowledge Base routes for Context Engine callbacks.

These service-to-service endpoints are mounted under `/v1/business/{id}` and
protected by the shared internal-service key. User-facing KB CRUD lives in
`api/v1/owner_workspace/knowledge_base/`.
"""

from fastapi import APIRouter, Depends
from shared_layer.exceptions import api_handler

from api.v1.internal.dependencies import verify_internal_service_key
from api.v1.owner_workspace.dependencies import get_knowledge_base_service
from models.knowledge_base.schemas import KBResolveRequest, KBTrackUsageRequest
from services.knowledge_base.knowledge_base_service import KnowledgeBaseService

router = APIRouter(
    prefix="/business",
    tags=["knowledge-base-internal"],
    dependencies=[Depends(verify_internal_service_key)],
)


@router.post(
    "/{business_id}/knowledge-base/resolve",
    summary="Resolve KB entries for context",
    description="Internal endpoint called by Context Engine to resolve applicable KB entries.",
)
@api_handler()
async def resolve_kb_entries(
    business_id: str,
    request: KBResolveRequest,
    service: KnowledgeBaseService = Depends(get_knowledge_base_service),
):
    """Resolve applicable KB entries for Context Engine prompt assembly."""
    result = service.resolve_for_context(
        business_id=business_id,
        domain=request.domain,
        subdomain=request.subdomain,
        project_id=request.project_id,
        document_id=request.document_id,
        active_tools=request.active_tools,
        token_budget=request.token_budget,
        entry_ids=request.entry_ids,
        auto_apply_only=request.auto_apply_only,
        entry_types=request.entry_types,
        max_entries=request.max_entries,
    )
    return {"success": True, "data": result}


@router.post(
    "/{business_id}/knowledge-base/track-usage",
    summary="Track KB entry usage",
    description="Internal endpoint called by Context Engine after LLM generation.",
)
@api_handler()
async def track_kb_entry_usage(
    business_id: str,
    request: KBTrackUsageRequest,
    service: KnowledgeBaseService = Depends(get_knowledge_base_service),
):
    """Track post-generation KB usage signals."""
    del business_id
    service.track_usage(request.entry_ids)
    return {"success": True}
