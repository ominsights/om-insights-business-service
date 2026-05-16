"""Platform-admin support routes.

Support lookups stay separate from business/user management so the admin package
does not grow into another catch-all route file.
"""

from fastapi import APIRouter, Depends
from shared_layer.exceptions import api_handler
from shared_layer.logging import StructuredLogger

from api.v1.auth.dependencies import get_current_admin
from api.v1.platform_admin.dependencies import get_platform_admin_business_service
from models.business.admin import PhoneLookupResponse
from services.platform_admin.platform_admin_service import PlatformAdminBusinessService

logger = StructuredLogger.get_logger("business-service")

router = APIRouter(prefix="/admin", tags=["platform-admin-support"])


@router.get(
    "/lookup/phone/{phone_number}",
    response_model=PhoneLookupResponse,
    summary="Lookup business by phone",
)
@api_handler()
async def lookup_by_phone(
    phone_number: str,
    current_admin: dict = Depends(get_current_admin),
    service: PlatformAdminBusinessService = Depends(
        get_platform_admin_business_service
    ),
):
    """Find a tenant business by phone number for support triage."""
    result = service.lookup_by_phone(phone_number)
    if not result:
        logger.info(
            "Platform admin phone lookup not found",
            admin_id=current_admin["sub"],
            phone_number=phone_number,
        )
        return PhoneLookupResponse(found=False)
    logger.info(
        "Platform admin phone lookup found",
        admin_id=current_admin["sub"],
        phone_number=phone_number,
        business_id=result["business_id"],
    )
    return PhoneLookupResponse(**result)
