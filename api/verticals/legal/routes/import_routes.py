"""Legal court-data import and sync routes."""

from fastapi import APIRouter, Depends, Response, status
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
    billing_scope,
    counts_against_active_matter_limit,
    provider_http_exception,
)
from models.billing_entitlements.enums import ActionKey
from models.verticals.legal import (
    ConfirmLegalMatterImportRequest,
    ImportLegalMatterPreviewRequest,
)
from services.verticals.legal.errors import LegalProviderError

router = APIRouter()


@router.post("/matters/{matter_id}/check-updates")
@api_handler()
async def check_matter_updates(
    matter_id: MatterId,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    try:
        result = await container.service.check_for_updates(scope.business_id, matter_id)
    except LegalProviderError as exc:
        raise provider_http_exception(exc) from exc
    return {"success": True, "data": result.model_dump(mode="json")}


@router.post("/matters/import-cnr/preview")
@api_handler()
async def preview_import_from_cnr(
    request: ImportLegalMatterPreviewRequest,
    response: Response,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    try:
        result = await container.service.preview_import_from_cnr(scope.business_id, request)
    except LegalProviderError as exc:
        raise provider_http_exception(exc) from exc
    if getattr(result, "status", None) in {
        "refreshing",
        "observed_case_detail",
        "refresh_timeout",
        "not_found_after_refresh",
        "provider_unavailable",
    }:
        response.status_code = status.HTTP_202_ACCEPTED
    return {"success": True, "data": result.model_dump(mode="json")}


@router.post("/matters/import-cnr/preview/{refresh_snapshot_id}")
@api_handler()
async def check_import_preview_refresh(
    refresh_snapshot_id: str,
    response: Response,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    try:
        result = await container.service.check_cnr_import_refresh(scope.business_id, refresh_snapshot_id)
    except LegalProviderError as exc:
        raise provider_http_exception(exc) from exc
    if getattr(result, "status", None) in {
        "refreshing",
        "observed_case_detail",
        "refresh_timeout",
        "not_found_after_refresh",
        "provider_unavailable",
    }:
        response.status_code = status.HTTP_202_ACCEPTED
    return {"success": True, "data": result.model_dump(mode="json")}


@router.post("/matters/import-cnr/confirm", status_code=status.HTTP_201_CREATED)
@api_handler()
def confirm_import_from_cnr(
    request: ConfirmLegalMatterImportRequest,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    entitlement_scope = billing_scope(scope)
    billing_metadata = {
        "operation": "legal_cnr_import_confirm",
        "snapshot_id": request.snapshot_id,
        "idempotency_key": f"legal_cnr_import_confirm:{request.snapshot_id}",
    }
    try:
        should_count_active_matter = container.service.import_confirm_requires_active_matter_capacity(
            scope.business_id,
            request.snapshot_id,
        )
    except LegalProviderError as exc:
        raise provider_http_exception(exc) from exc
    if should_count_active_matter:
        check_entitlement(
            action_key=ActionKey.CREATE_LEGAL_MATTER.value,
            scope=entitlement_scope,
            metadata=billing_metadata,
        )
    try:
        result = container.service.confirm_import_from_snapshot(
            scope.business_id,
            request,
            generated_by=scope.user_id,
        )
    except LegalProviderError as exc:
        raise provider_http_exception(exc) from exc
    if result.created_new_matter and counts_against_active_matter_limit(result.matter.status):
        record_entitled_usage(
            action_key=ActionKey.CREATE_LEGAL_MATTER.value,
            scope=entitlement_scope,
            metadata=billing_metadata,
        )
    return {"success": True, "data": result.model_dump(mode="json")}


@router.get("/matters/{matter_id}/source-snapshot")
@api_handler()
def get_matter_source_snapshot(
    matter_id: MatterId,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    try:
        snapshot = container.service.get_source_snapshot(scope.business_id, matter_id)
    except LegalProviderError as exc:
        raise provider_http_exception(exc) from exc
    return {
        "success": True,
        "data": {"source_snapshot": snapshot.model_dump(mode="json")},
    }
