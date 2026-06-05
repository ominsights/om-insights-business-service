"""Legal obligation review and extraction routes."""

from fastapi import APIRouter, Depends, Query
from shared_layer.exceptions import api_handler

from api.v1.billing.dependencies import check_entitlement, record_entitled_usage
from api.verticals.legal.dependencies import (
    LegalScope,
    LegalVerticalContainer,
    get_legal_container,
    get_legal_scope,
)
from api.verticals.legal.routes.common import (
    ActionId,
    DocumentId,
    MatterId,
    billing_scope,
    provider_http_exception,
)
from models.billing_entitlements.enums import ActionKey
from models.verticals.legal import (
    LinkLegalObligationProofDocumentsRequest,
    RequestLegalObligationReviewRunRequest,
    ReviewLegalObligationRequest,
)
from services.verticals.legal.errors import LegalProviderError

router = APIRouter()


@router.get("/matters/{matter_id}/obligations")
@api_handler()
def list_matter_obligations(
    matter_id: MatterId,
    include_dismissed: bool = Query(
        False,
        description="Include dismissed/restorable obligation candidates for audit views.",
    ),
    review_status: str | None = Query(None, description="Filter by review status."),
    lifecycle_status: str | None = Query(None, description="Filter by lifecycle status."),
    source_type: str | None = Query(None, description="Filter by AI/source provenance type."),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    try:
        obligations = container.service.list_obligations(
            scope.business_id,
            matter_id,
            include_dismissed=include_dismissed,
            review_status=review_status,
            lifecycle_status=lifecycle_status,
            source_type=source_type,
            limit=limit,
            offset=offset,
        )
        total = container.service.count_obligations(
            scope.business_id,
            matter_id,
            include_dismissed=include_dismissed,
            review_status=review_status,
            lifecycle_status=lifecycle_status,
            source_type=source_type,
        )
    except LegalProviderError as exc:
        raise provider_http_exception(exc) from exc
    return {
        "success": True,
        "data": {
            "obligations": obligations,
            "page": {"limit": limit, "offset": offset, "total": total},
        },
    }


@router.post("/matters/{matter_id}/obligations/review")
@api_handler()
def request_matter_obligation_review(
    matter_id: MatterId,
    request: RequestLegalObligationReviewRunRequest,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    entitlement_scope = billing_scope(scope)
    try:
        rate_idempotency_key = container.service.obligation_review_rate_idempotency_key(
            scope.business_id,
            matter_id,
            request,
        )
    except LegalProviderError as exc:
        raise provider_http_exception(exc) from exc
    billing_metadata = {
        "operation": "legal_matter_obligation_review",
        "matter_id": matter_id,
    }
    if rate_idempotency_key:
        billing_metadata["idempotency_key"] = rate_idempotency_key
    decision = check_entitlement(
        action_key=ActionKey.EXTRACT_LEGAL_OBLIGATIONS.value,
        scope=entitlement_scope,
        metadata=billing_metadata,
    )
    try:
        result = container.service.request_obligation_review_run(
            scope.business_id,
            matter_id,
            request,
            requested_by=scope.user_id,
            plan_code=decision.current_plan,
        )
    except LegalProviderError as exc:
        raise provider_http_exception(exc) from exc
    if result.status not in {"failed", "skipped"}:
        record_entitled_usage(
            action_key=ActionKey.EXTRACT_LEGAL_OBLIGATIONS.value,
            scope=entitlement_scope,
            metadata={
                **billing_metadata,
                "run_id": result.run_id,
                "idempotency_key": f"legal_matter_obligation_review_run:{result.run_id}",
                "status": result.status,
            },
        )
    return {"success": True, "data": {"obligation_review_run": result.model_dump(mode="json")}}


@router.get("/matters/{matter_id}/obligations/review-status")
@api_handler()
def get_matter_obligation_review_status(
    matter_id: MatterId,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    try:
        result = container.service.get_obligation_review_status(
            business_id=scope.business_id,
            matter_id=matter_id,
        )
    except LegalProviderError as exc:
        raise provider_http_exception(exc) from exc
    return {"success": True, "data": {"obligation_review_run": result.model_dump(mode="json")}}


@router.post("/matters/{matter_id}/obligations/{action_id}/review")
@api_handler()
def review_matter_obligation(
    matter_id: MatterId,
    action_id: ActionId,
    request: ReviewLegalObligationRequest,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    try:
        obligation = container.service.review_obligation(
            scope.business_id,
            matter_id,
            action_id,
            request,
            reviewed_by=scope.user_id,
        )
    except LegalProviderError as exc:
        raise provider_http_exception(exc) from exc
    return {"success": True, "data": {"obligation": obligation}}


@router.patch("/matters/{matter_id}/obligations/{action_id}")
@api_handler()
def patch_matter_obligation(
    matter_id: MatterId,
    action_id: ActionId,
    request: ReviewLegalObligationRequest,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    try:
        obligation = container.service.review_obligation(
            scope.business_id,
            matter_id,
            action_id,
            request,
            reviewed_by=scope.user_id,
        )
    except LegalProviderError as exc:
        raise provider_http_exception(exc) from exc
    return {"success": True, "data": {"obligation": obligation}}


@router.post("/matters/{matter_id}/obligations/{action_id}/restore")
@api_handler()
def restore_matter_obligation(
    matter_id: MatterId,
    action_id: ActionId,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    try:
        obligation = container.service.restore_obligation(
            scope.business_id,
            matter_id,
            action_id,
            restored_by=scope.user_id,
        )
    except LegalProviderError as exc:
        raise provider_http_exception(exc) from exc
    return {"success": True, "data": {"obligation": obligation}}


@router.post("/matters/{matter_id}/obligations/{action_id}/proof-documents")
@api_handler()
def link_matter_obligation_proof_documents(
    matter_id: MatterId,
    action_id: ActionId,
    request: LinkLegalObligationProofDocumentsRequest,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    try:
        obligation = container.service.link_obligation_proof_documents(
            scope.business_id,
            matter_id,
            action_id,
            request,
            reviewed_by=scope.user_id,
        )
    except LegalProviderError as exc:
        raise provider_http_exception(exc) from exc
    return {"success": True, "data": {"obligation": obligation}}


@router.delete("/matters/{matter_id}/obligations/{action_id}/proof-documents/{document_id}")
@api_handler()
def unlink_matter_obligation_proof_document(
    matter_id: MatterId,
    action_id: ActionId,
    document_id: DocumentId,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    try:
        obligation = container.service.unlink_obligation_proof_document(
            scope.business_id,
            matter_id,
            action_id,
            document_id,
            reviewed_by=scope.user_id,
        )
    except LegalProviderError as exc:
        raise provider_http_exception(exc) from exc
    return {"success": True, "data": {"obligation": obligation}}
