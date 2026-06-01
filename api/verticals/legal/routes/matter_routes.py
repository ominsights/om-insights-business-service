"""Legal matter workspace routes."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from shared_layer.exceptions import api_handler

from api.v1.billing.dependencies import check_entitlement, record_entitled_usage
from api.verticals.legal.dependencies import (
    LegalScope,
    LegalVerticalContainer,
    get_legal_container,
    get_legal_scope,
)
from api.verticals.legal.routes.common import (
    MatterId,
    activates_matter_capacity,
    billing_scope,
    counts_against_active_matter_limit,
    provider_http_exception,
    reject_system_managed_matter_status,
)
from models.billing_entitlements.enums import ActionKey
from models.verticals.legal import (
    CreateLegalMatterRequest,
    LegalMatterIntelligenceRefreshRequest,
    LinkLegalMatterDocumentsRequest,
    MatterStatus,
    UpdateLegalMatterRequest,
)
from models.verticals.legal.fingerprints import stable_hash
from services.verticals.legal.errors import LegalProviderError

router = APIRouter()


def _brief_refresh_rate_idempotency_key(
    *,
    matter_id: str,
    include_research: bool,
    current_status: dict,
) -> str:
    """Build a route-level idempotency key for identical refresh clicks.

    The durable run id is only known after the service creates or reuses a
    summary row. This key protects the rate limiter from rapid repeat clicks
    against the same visible source state while still changing when the latest
    completed summary, source delta, or research option changes.
    """

    return "legal_case_intelligence_brief_refresh:" + stable_hash(
        {
            "matter_id": matter_id,
            "include_research": include_research,
            "latest_summary_id": current_status.get("latest_summary_id"),
            "summary_id": current_status.get("summary_id"),
            "refresh_status": current_status.get("refresh_status"),
            "refresh_mode": current_status.get("refresh_mode"),
            "brief_source_status": current_status.get("brief_source_status"),
            "source_delta_count": current_status.get("source_delta_count"),
            "reviewable_source_delta_count": current_status.get("reviewable_source_delta_count"),
            "source_change_types": current_status.get("source_change_types"),
            "source_delta_summary": current_status.get("source_delta_summary"),
            "court_signal_count": current_status.get("court_signal_count"),
            "highest_signal_severity": current_status.get("highest_signal_severity"),
        }
    )


def _matter_document_link_idempotency_key(*, matter_id: str, request: LinkLegalMatterDocumentsRequest) -> str:
    links = [
        {
            "document_id": link.document_id,
            "role": getattr(link.role, "value", link.role),
        }
        for link in request.normalized_links()
    ]
    return "legal_matter_document_link:" + stable_hash({"matter_id": matter_id, "links": links})


@router.get("/matters")
@api_handler()
def list_matters(
    status_filter: MatterStatus | None = Query(default=None, alias="status"),
    q: str | None = Query(default=None, min_length=1, max_length=120),
    date_filter: Literal["today", "week", "this_month", "next_month"] | None = Query(default=None, alias="date"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    matters, total = container.service.list_matters(
        scope.business_id,
        status=status_filter.value if status_filter else None,
        query_text=q,
        date_filter=date_filter,
        page=page,
        page_size=page_size,
    )
    return {
        "success": True,
        "data": {
            "matters": matters,
            "total": total,
            "page": page,
            "page_size": page_size,
        },
    }


@router.get("/dashboard-summary")
@api_handler()
def get_dashboard_summary(
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    summary = container.service.get_dashboard_summary(scope.business_id)
    return {"success": True, "data": {"summary": summary}}


@router.post("/matters", status_code=status.HTTP_201_CREATED)
@api_handler()
def create_matter(
    request: CreateLegalMatterRequest,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    entitlement_scope = billing_scope(scope)
    reject_system_managed_matter_status(request.status)
    should_count_active_matter = counts_against_active_matter_limit(request.status)
    if should_count_active_matter:
        check_entitlement(action_key=ActionKey.CREATE_LEGAL_MATTER.value, scope=entitlement_scope)
    try:
        matter = container.service.create_matter(scope.business_id, request)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    if should_count_active_matter:
        record_entitled_usage(action_key=ActionKey.CREATE_LEGAL_MATTER.value, scope=entitlement_scope)
    return {"success": True, "data": {"matter": matter}}


@router.get("/matters/{matter_id}")
@api_handler()
def get_matter(
    matter_id: MatterId,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    matter = container.service.get_matter(scope.business_id, matter_id)
    if not matter:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Legal matter not found")
    return {"success": True, "data": {"matter": matter}}


@router.patch("/matters/{matter_id}")
@api_handler()
def update_matter(
    matter_id: MatterId,
    request: UpdateLegalMatterRequest,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    entitlement_scope = billing_scope(scope)
    should_count_active_matter = False
    if request.status is not None:
        reject_system_managed_matter_status(request.status)
        current_matter = container.service.get_matter(scope.business_id, matter_id)
        if not current_matter:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Legal matter not found")
        should_count_active_matter = activates_matter_capacity(current_matter.get("status"), request.status)
        if should_count_active_matter:
            check_entitlement(action_key=ActionKey.CREATE_LEGAL_MATTER.value, scope=entitlement_scope)
    try:
        matter = container.service.update_matter(scope.business_id, matter_id, request)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except LegalProviderError as exc:
        raise provider_http_exception(exc) from exc
    if not matter:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Legal matter not found")
    if should_count_active_matter:
        record_entitled_usage(action_key=ActionKey.CREATE_LEGAL_MATTER.value, scope=entitlement_scope)
    return {"success": True, "data": {"matter": matter}}


@router.delete("/matters/{matter_id}")
@api_handler()
def delete_matter(
    matter_id: MatterId,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    try:
        deleted = container.service.delete_matter(scope.business_id, matter_id)
    except LegalProviderError as exc:
        raise provider_http_exception(exc) from exc
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Legal matter not found")
    return {"success": True, "data": {"matter_id": matter_id, "deleted": True}}


@router.post("/matters/{matter_id}/documents/link")
@api_handler()
def link_matter_documents(
    matter_id: MatterId,
    request: LinkLegalMatterDocumentsRequest,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    entitlement_scope = billing_scope(scope)
    billing_metadata = {
        "operation": "legal_matter_document_link",
        "matter_id": matter_id,
        "idempotency_key": _matter_document_link_idempotency_key(matter_id=matter_id, request=request),
    }
    check_entitlement(
        action_key=ActionKey.LINK_MATTER_DOCUMENT.value,
        scope=entitlement_scope,
        metadata=billing_metadata,
    )
    try:
        matter = container.service.link_documents(scope.business_id, matter_id, request)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except LegalProviderError as exc:
        raise provider_http_exception(exc) from exc
    record_entitled_usage(
        action_key=ActionKey.LINK_MATTER_DOCUMENT.value,
        scope=entitlement_scope,
        metadata=billing_metadata,
    )
    return {"success": True, "data": {"matter": matter}}


@router.post("/matters/{matter_id}/intelligence-brief/refresh")
@api_handler()
def refresh_matter_intelligence_brief(
    matter_id: MatterId,
    request: LegalMatterIntelligenceRefreshRequest | None = None,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    entitlement_scope = billing_scope(scope)
    refresh_request = request or LegalMatterIntelligenceRefreshRequest()
    try:
        current_status = container.service.get_matter_ai_summary_status(
            business_id=scope.business_id,
            matter_id=matter_id,
        )
        billing_metadata = {
            "operation": "legal_case_intelligence_brief_refresh",
            "matter_id": matter_id,
            "idempotency_key": _brief_refresh_rate_idempotency_key(
                matter_id=matter_id,
                include_research=bool(refresh_request.include_research),
                current_status=current_status,
            ),
        }
        if current_status.get("can_refresh") or refresh_request.include_research:
            check_entitlement(
                action_key=ActionKey.QUERY.value,
                scope=entitlement_scope,
                metadata=billing_metadata,
            )
        refresh = container.service.request_matter_intelligence_brief_refresh(
            business_id=scope.business_id,
            matter_id=matter_id,
            generated_by=scope.user_id,
            include_research=bool(refresh_request.include_research),
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except LegalProviderError as exc:
        raise provider_http_exception(exc) from exc
    if refresh.get("refresh_status") == "queued":
        summary_usage_key = refresh.get("summary_id") or billing_metadata["idempotency_key"]
        record_entitled_usage(
            action_key=ActionKey.QUERY.value,
            scope=entitlement_scope,
            metadata={
                **billing_metadata,
                "research_policy": refresh.get("research_policy"),
                "summary_id": refresh.get("summary_id"),
                "source_delta_count": refresh.get("source_delta_count"),
                "idempotency_key": f"legal_case_intelligence_brief_refresh_run:{summary_usage_key}",
            },
        )
    return {"success": True, "data": refresh}


@router.get("/matters/{matter_id}/intelligence-brief/latest")
@api_handler()
def get_matter_intelligence_brief_latest(
    matter_id: MatterId,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    try:
        summary = container.service.get_matter_ai_summary_latest(
            business_id=scope.business_id,
            matter_id=matter_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except LegalProviderError as exc:
        raise provider_http_exception(exc) from exc
    return {"success": True, "data": summary}


@router.get("/matters/{matter_id}/intelligence-brief/status")
@api_handler()
def get_matter_intelligence_brief_status(
    matter_id: MatterId,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    try:
        summary_status = container.service.get_matter_ai_summary_status(
            business_id=scope.business_id,
            matter_id=matter_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except LegalProviderError as exc:
        raise provider_http_exception(exc) from exc
    return {"success": True, "data": summary_status}
