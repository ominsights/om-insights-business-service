"""Legal court-update review routes."""

from fastapi import APIRouter, Depends
from shared_layer.exceptions import api_handler

from adapters.verticals.legal.exceptions import LegalProviderError
from api.verticals.legal.dependencies import (
    LegalScope,
    LegalVerticalContainer,
    get_legal_container,
    get_legal_scope,
)
from api.verticals.legal.routes.common import (
    ChangeId,
    MatterId,
    provider_http_exception,
)
from models.verticals.legal import ReviewLegalChangeSignalRequest

router = APIRouter()


@router.get("/matters/{matter_id}/change-signals")
@api_handler()
def list_matter_change_signals(
    matter_id: MatterId,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    try:
        change_signals = container.service.list_change_signals(
            scope.business_id, matter_id
        )
    except LegalProviderError as exc:
        raise provider_http_exception(exc) from exc
    return {"success": True, "data": {"change_signals": change_signals}}


@router.patch("/matters/{matter_id}/change-signals/{change_id}")
@api_handler()
def review_matter_change_signal(
    matter_id: MatterId,
    change_id: ChangeId,
    request: ReviewLegalChangeSignalRequest,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    try:
        change_signal = container.service.review_change_signal(
            scope.business_id,
            matter_id,
            change_id,
            request,
            reviewed_by=scope.user_id,
        )
    except LegalProviderError as exc:
        raise provider_http_exception(exc) from exc
    return {"success": True, "data": {"change_signal": change_signal}}
