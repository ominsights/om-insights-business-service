"""
Status Service.

Handles business status lifecycle transitions.
Uses shared_layer for logging.
"""

import sys
sys.path.insert(0, '..')

from datetime import datetime
from typing import Optional

from models.business import Business, BusinessStatus
from models.requests import ChangeStatusRequest, ChangeStatusResponse
from repositories.business_repository import BusinessRepository
from shared_layer.logging import StructuredLogger

logger = StructuredLogger.get_logger("business-service")


class StatusService:
    """
    Service for business status management.
    
    Handles status transitions following the lifecycle:
    DRAFT → ACTIVE
    ACTIVE → SUSPENDED
    SUSPENDED → ACTIVE
    """
    
    def __init__(self, business_repo: BusinessRepository):
        """Initialize with dependencies."""
        self._business_repo = business_repo

    def change_status(
        self,
        business_id: str,
        request: ChangeStatusRequest,
    ) -> Optional[ChangeStatusResponse]:
        """
        Change business status.
        
        Args:
            business_id: Business to update
            request: Status change request
            
        Returns:
            Status change response if successful, None if business not found
            
        Raises:
            ValueError: If status transition is invalid
        """
        business = self._business_repo.get_by_id(business_id)
        
        if not business:
            return None
        
        # Validate transition
        if not business.can_transition_to(request.new_status):
            raise ValueError(
                f"Invalid status transition: {business.status.value} → {request.new_status.value}"
            )
        
        previous_status = business.status
        
        # Handle special transitions
        activated_at = None
        if request.new_status == BusinessStatus.LIVE or request.new_status == BusinessStatus.ACTIVE:
            activated_at = datetime.utcnow()
        
        # Update status
        updated = self._business_repo.update_status(
            business_id,
            request.new_status,
            activated_at=activated_at,
        )
        
        if updated:
            logger.info(
                f"Business {business_id} status changed: "
                f"{previous_status.value} → {request.new_status.value}"
            )
            
            return ChangeStatusResponse(
                business_id=business_id,
                previous_status=previous_status,
                new_status=request.new_status,
                changed_at=datetime.utcnow(),
                message=self._get_status_message(request.new_status),
            )
        
        return None

    def get_status(self, business_id: str) -> Optional[BusinessStatus]:
        """Get current status of a business."""
        business = self._business_repo.get_by_id(business_id)
        return business.status if business else None

    def _get_status_message(self, status: BusinessStatus) -> str:
        """Get user-friendly message for status."""
        messages = {
            BusinessStatus.DRAFT: "Business is in draft mode. Complete registration to proceed.",
            BusinessStatus.ACTIVE: "Business is active. All tools are available.",
            BusinessStatus.SUSPENDED: "Business is suspended. Contact support for assistance.",
            # Legacy
            BusinessStatus.PENDING: "Business is pending review.",
            BusinessStatus.VERIFIED: "Business is verified. Ready to go live!",
            BusinessStatus.LIVE: "Business is live!",
        }
        return messages.get(status, "Status updated.")
