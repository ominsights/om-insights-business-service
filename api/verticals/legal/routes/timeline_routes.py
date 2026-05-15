"""Legal timeline and post-hearing capture routes."""

from fastapi import APIRouter, Depends
from shared_layer.exceptions import api_handler

from adapters.verticals.legal.exceptions import LegalProviderError
from api.v1.billing.dependencies import check_entitlement, record_entitled_usage
from api.verticals.legal.dependencies import (
    LegalScope,
    LegalVerticalContainer,
    get_legal_container,
    get_legal_scope,
)
from api.verticals.legal.routes.common import (
    MatterId,
    TimelineEventId,
    business_mode_scope,
    provider_http_exception,
)
from models.business_mode.enums import ActionKey
from models.verticals.legal import (
    LinkLegalTimelineDocumentRequest,
    LogLegalHearingOutcomeRequest,
)

router = APIRouter()


@router.get("/matters/{matter_id}/timeline")
@api_handler()
def list_matter_timeline(
    matter_id: MatterId,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    try:
        timeline = container.service.list_timeline(scope.business_id, matter_id)
    except LegalProviderError as exc:
        raise provider_http_exception(exc) from exc
    return {"success": True, "data": {"timeline_events": timeline}}


@router.post("/matters/{matter_id}/timeline/{event_id}/document")
@api_handler()
def link_timeline_document(
    matter_id: MatterId,
    event_id: TimelineEventId,
    request: LinkLegalTimelineDocumentRequest,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    entitlement_scope = business_mode_scope(scope)
    check_entitlement(
        action_key=ActionKey.LINK_MATTER_DOCUMENT.value, scope=entitlement_scope
    )
    try:
        event = container.service.link_timeline_document(
            scope.business_id, matter_id, event_id, request
        )
    except LegalProviderError as exc:
        raise provider_http_exception(exc) from exc
    record_entitled_usage(
        action_key=ActionKey.LINK_MATTER_DOCUMENT.value, scope=entitlement_scope
    )
    return {"success": True, "data": {"timeline_event": event}}


@router.delete("/matters/{matter_id}/timeline/{event_id}/documents/{document_id}")
@api_handler()
def unlink_timeline_document(
    matter_id: MatterId,
    event_id: TimelineEventId,
    document_id: str,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    try:
        event = container.service.unlink_timeline_document(
            scope.business_id,
            matter_id,
            event_id,
            document_id,
        )
    except LegalProviderError as exc:
        raise provider_http_exception(exc) from exc
    return {"success": True, "data": {"timeline_event": event}}


@router.post("/matters/{matter_id}/timeline/post-hearing")
@api_handler()
def log_matter_hearing_outcome(
    matter_id: MatterId,
    request: LogLegalHearingOutcomeRequest,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    try:
        result = container.service.log_hearing_outcome(
            scope.business_id,
            matter_id,
            request,
            created_by=scope.user_id,
        )
    except LegalProviderError as exc:
        raise provider_http_exception(exc) from exc
    return {"success": True, "data": result.model_dump(mode="json")}
