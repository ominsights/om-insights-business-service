"""Internal learning-observation routes for Context Engine callbacks."""

from fastapi import APIRouter, Depends
from shared_layer.exceptions import api_handler

from api.v1.internal.dependencies import (
    get_learning_observation_service,
    verify_internal_service_key,
)
from models.learning_observations import (
    LearningObservationIngestRequest,
)
from services.learning_observations import LearningObservationService

router = APIRouter(
    prefix="/business",
    tags=["learning-observations-internal"],
    dependencies=[Depends(verify_internal_service_key)],
)


@router.post(
    "/{business_id}/learning-observations",
    summary="Record observe-only learning candidates",
    description="Internal endpoint called by Context Engine after LLM generation.",
)
@api_handler()
async def record_learning_observations(
    business_id: str,
    request: LearningObservationIngestRequest,
    service: LearningObservationService = Depends(get_learning_observation_service),
):
    """Store CE learning observations without promoting them to Knowledge Base."""
    return {
        "success": True,
        "data": service.record_observations(business_id, request),
    }
