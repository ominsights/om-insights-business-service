"""Legal hearing-readiness packet routes."""

from fastapi import APIRouter, Depends, HTTPException, status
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
    PacketId,
    billing_scope,
    provider_http_exception,
)
from models.billing_entitlements.enums import ActionKey
from models.verticals.legal import (
    AugmentLegalReadinessRequest,
    LegalReadinessPacketFeedbackRequest,
)
from services.verticals.legal.errors import LegalProviderError

router = APIRouter()


@router.post("/matters/{matter_id}/readiness/prepare")
@api_handler()
def prepare_matter_readiness_packet(
    matter_id: MatterId,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    entitlement_scope = billing_scope(scope)
    check_entitlement(action_key=ActionKey.GENERATE_HEARING_PACKET.value, scope=entitlement_scope)
    try:
        packet = container.service.prepare_readiness_packet(
            scope.business_id,
            matter_id,
            generated_by=scope.user_id,
        )
    except LegalProviderError as exc:
        raise provider_http_exception(exc) from exc
    record_entitled_usage(action_key=ActionKey.GENERATE_HEARING_PACKET.value, scope=entitlement_scope)
    return {"success": True, "data": {"packet": packet}}


@router.post("/matters/{matter_id}/readiness/augment")
@api_handler()
def augment_matter_readiness_packet(
    matter_id: MatterId,
    request: AugmentLegalReadinessRequest,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    entitlement_scope = billing_scope(scope)
    decision = check_entitlement(action_key=ActionKey.GENERATE_HEARING_PACKET.value, scope=entitlement_scope)
    try:
        packet = container.service.augment_readiness_packet(
            scope.business_id,
            matter_id,
            request,
            generated_by=scope.user_id,
            plan_code=decision.current_plan,
        )
    except LegalProviderError as exc:
        raise provider_http_exception(exc) from exc
    packet_id = packet.get("packet_id") or request.base_packet_id
    record_entitled_usage(
        action_key=ActionKey.GENERATE_HEARING_PACKET.value,
        scope=entitlement_scope,
        metadata={
            "operation": "legal_readiness_packet_augment",
            "matter_id": matter_id,
            "base_packet_id": request.base_packet_id,
            "packet_id": packet.get("packet_id"),
            "idempotency_key": f"legal_readiness_packet_augment:{packet_id}",
        },
    )
    return {"success": True, "data": {"packet": packet}}


@router.get("/matters/{matter_id}/readiness/latest")
@api_handler()
def get_latest_matter_readiness_packet(
    matter_id: MatterId,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    try:
        packet = container.service.get_latest_readiness_packet(scope.business_id, matter_id)
    except LegalProviderError as exc:
        raise provider_http_exception(exc) from exc
    return {"success": True, "data": {"packet": packet}}


@router.get("/matters/{matter_id}/readiness/{packet_id}")
@api_handler()
def get_matter_readiness_packet(
    matter_id: MatterId,
    packet_id: PacketId,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    try:
        packet = container.service.get_readiness_packet(scope.business_id, matter_id, packet_id)
    except LegalProviderError as exc:
        raise provider_http_exception(exc) from exc
    if not packet:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Readiness packet not found")
    return {"success": True, "data": {"packet": packet}}


@router.patch("/matters/{matter_id}/readiness/{packet_id}/feedback")
@api_handler()
def submit_readiness_packet_feedback(
    matter_id: MatterId,
    packet_id: PacketId,
    request: LegalReadinessPacketFeedbackRequest,
    scope: LegalScope = Depends(get_legal_scope),
    container: LegalVerticalContainer = Depends(get_legal_container),
):
    try:
        updated = container.service.submit_readiness_packet_feedback(
            scope.business_id,
            matter_id,
            packet_id,
            request,
            feedback_by=scope.user_id,
        )
    except LegalProviderError as exc:
        raise provider_http_exception(exc) from exc
    if not updated:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Readiness packet not found")
    return {"success": True, "data": {"packet": updated}}
