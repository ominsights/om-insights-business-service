"""Legal timeline and post-hearing capture routes."""

from fastapi import APIRouter, Depends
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
    TimelineEventId,
    billing_scope,
    provider_http_exception,
)
from models.billing_entitlements.enums import ActionKey
from models.verticals.legal import (
    LinkLegalTimelineDocumentRequest,
    LogLegalHearingOutcomeRequest,
)
from models.verticals.legal.fingerprints import stable_hash
from services.verticals.legal.errors import LegalProviderError

router = APIRouter()


def _timeline_document_link_idempotency_key(
    *,
    matter_id: str,
    event_id: str,
    request: LinkLegalTimelineDocumentRequest,
) -> str:
    return "legal_timeline_document_link:" + stable_hash(
        {
            "matter_id": matter_id,
            "event_id": event_id,
            "document_id": request.document_id,
            "role": getattr(request.role, "value", request.role),
        }
    )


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
    entitlement_scope = billing_scope(scope)
    billing_metadata = {
        "operation": "legal_timeline_document_link",
        "matter_id": matter_id,
        "event_id": event_id,
        "document_id": request.document_id,
        "idempotency_key": _timeline_document_link_idempotency_key(
            matter_id=matter_id,
            event_id=event_id,
            request=request,
        ),
    }
    check_entitlement(
        action_key=ActionKey.LINK_MATTER_DOCUMENT.value,
        scope=entitlement_scope,
        metadata=billing_metadata,
    )
    try:
        event = container.service.link_timeline_document(scope.business_id, matter_id, event_id, request)
    except LegalProviderError as exc:
        raise provider_http_exception(exc) from exc
    record_entitled_usage(
        action_key=ActionKey.LINK_MATTER_DOCUMENT.value,
        scope=entitlement_scope,
        metadata=billing_metadata,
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
