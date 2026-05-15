"""Owner dashboard analytics compatibility route.

The Angular owner dashboard still calls `/v1/businesses/me/analytics`. A real
analytics service should replace this zeroed snapshot later; until then this
route preserves the existing API contract without mixing analytics placeholders
into profile, document, or attention route modules.
"""

from fastapi import APIRouter, Depends, HTTPException
from shared_layer.exceptions import api_handler

from api.v1.auth.dependencies import get_current_user

router = APIRouter(prefix="/businesses", tags=["dashboard"])


@router.get(
    "/me/analytics",
    summary="Get my analytics",
    description="Get analytics for current user's business.",
)
@api_handler()
async def get_my_analytics(
    start_date: str | None = None,
    end_date: str | None = None,
    current_user: dict = Depends(get_current_user),
):
    """Return the existing owner-dashboard analytics envelope.

    This is intentionally thin and explicit: Business Service does not yet have
    a production analytics aggregate for this dashboard card, but the UI depends
    on this stable response shape. Add real aggregation behind a service before
    changing the payload semantics.
    """
    business_id = current_user.get("business_id")
    if not business_id:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NO_BUSINESS",
                "message": "You haven't registered a business yet",
            },
        )

    return {
        "success": True,
        "data": {
            "period": {
                "start_date": start_date or "2025-01-01",
                "end_date": end_date or "2025-01-30",
            },
            "summary": {
                "total_conversations": 0,
                "total_messages": 0,
                "unique_customers": 0,
                "avg_response_time_ms": 0,
                "satisfaction_score": 0,
            },
            "daily_stats": [],
            "top_tools": [],
        },
    }
