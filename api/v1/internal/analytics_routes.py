"""
Internal analytics routes.

Service-to-service ingestion endpoints used by Context Engine for
post-query turn-signal tracking.
"""

from fastapi import APIRouter, Depends
from shared_layer.exceptions import api_handler

from api.v1.internal.dependencies import (
    get_turn_signal_service,
    verify_internal_service_key,
)
from models.turn_signals import TurnSignalRequest
from services.chat_sessions.turn_signal_service import TurnSignalService

internal_analytics_router = APIRouter(
    prefix="/business",
    tags=["analytics-internal"],
    dependencies=[Depends(verify_internal_service_key)],
)


@internal_analytics_router.post(
    "/{business_id}/turn-signals",
    summary="Track post-query turn signals",
    description="Internal endpoint called by Context Engine after response generation.",
)
@api_handler()
async def track_turn_signals(
    business_id: str,
    request: TurnSignalRequest,
    service: TurnSignalService = Depends(get_turn_signal_service),
):
    return {"success": True, "data": service.track_turn(business_id, request)}
