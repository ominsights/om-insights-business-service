"""Business-owner registration routes.

These endpoints are the pre-workspace owner flow: authenticated users can read
the domain catalog and register their first business. Existing owner workspace
routes live in narrower sibling modules.
"""

from fastapi import APIRouter, Depends, HTTPException, status
from shared_layer.exceptions import api_handler
from shared_layer.logging import StructuredLogger

from api.v1.auth.dependencies import get_current_user
from api.v1.owner_workspace.dependencies import get_registration_service
from exceptions import BusinessAlreadyExistsException
from models.business_profile.registration import RegisterBusinessRequest
from services.business_profile.domain_catalog_service import (
    UnsupportedRegistrationDomainError,
    get_domain_catalog,
)
from services.identity.registration_service import (
    RegistrationService,
    UserAlreadyHasBusinessError,
)

logger = StructuredLogger.get_logger("business-service")
router = APIRouter(prefix="/businesses", tags=["business-registration"])


@router.get(
    "/domain-catalog",
    summary="Get domain catalog",
    description="Return vertical/domain choices for business registration. Requires auth but no registered business.",
)
@api_handler()
async def get_business_domain_catalog(current_user: dict = Depends(get_current_user)):
    """Return available domains/subdomains for business registration."""
    del current_user
    return {"success": True, "data": get_domain_catalog()}


@router.post(
    "/register",
    status_code=status.HTTP_201_CREATED,
    summary="Register business",
    description="Register a new business for the authenticated user. Business is immediately active.",
)
@api_handler()
async def register_business(
    request: RegisterBusinessRequest,
    current_user: dict = Depends(get_current_user),
    service: RegistrationService = Depends(get_registration_service),
):
    """Register a new business for the current authenticated user."""
    logger.info(
        "Registration request received",
        component="RegistrationRoutes",
        operation="register_business",
        user_id=current_user.get("sub"),
        has_business_id=bool(current_user.get("business_id")),
        domain=request.domain,
        subdomain=request.subdomain,
    )

    try:
        return await service.register_for_authenticated_user(request, current_user=current_user)
    except UserAlreadyHasBusinessError:
        logger.warning(
            "User already has a business",
            component="RegistrationRoutes",
            operation="register_business_rejected",
            user_id=current_user.get("sub"),
            existing_business_id=current_user.get("business_id"),
        )
        raise HTTPException(
            status_code=400,
            detail={
                "code": "BUSINESS_EXISTS",
                "message": "You already have a registered business",
            },
        )
    except UnsupportedRegistrationDomainError as exc:
        logger.warning(
            "Registration rejected for unsupported domain",
            component="RegistrationRoutes",
            operation="register_business_unsupported_domain",
            user_id=current_user.get("sub"),
            domain=request.domain,
            subdomain=request.subdomain,
        )
        raise HTTPException(
            status_code=400,
            detail={
                "code": "UNSUPPORTED_BUSINESS_DOMAIN",
                "message": str(exc),
            },
        )
    except ValueError as exc:
        logger.error(
            "Registration failed - business already exists",
            component="RegistrationRoutes",
            operation="register_business_failed",
            user_id=current_user.get("sub"),
            error_message=str(exc)[:200],
        )
        existing_business_name = str(exc).split(": ")[-1] if ": " in str(exc) else "Unknown"
        raise BusinessAlreadyExistsException(identifier=request.phone, existing_business_name=existing_business_name)
