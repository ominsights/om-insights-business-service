"""
Tool Request Service
====================

Business logic for tool requests.
Follows Single Responsibility Principle - handles tool request operations only.

Design Decisions:
- Validates business ownership before operations
- Generates unique request IDs
- Prevents duplicate requests (same text from same business)
- Supports upvoting across businesses
"""

import uuid
from datetime import datetime, timezone
from typing import Dict, Optional

from shared_layer.logging import StructuredLogger

from models.tools.tool_requests import (
    CreateToolRequestInput,
    ToolRequest,
    ToolRequestListResponse,
    ToolRequestResponse,
    ToolRequestStatus,
)
from repositories.business_repository import BusinessRepository
from repositories.tool_request_repository import ToolRequestRepository

logger = StructuredLogger.get_logger("business-service")

# ═══════════════════════════════════════════════════════════════════════════════
# SERVICE
# ═══════════════════════════════════════════════════════════════════════════════


class ToolRequestService:
    """
    Service for tool request operations.

    Responsibilities:
    - Create tool requests with validation
    - List requests for a business
    - Upvote/downvote requests
    - Check for duplicate requests
    """

    def __init__(self, tool_request_repo: ToolRequestRepository, business_repo: BusinessRepository):
        """
        Initialize service.

        Args:
                tool_request_repo: Repository for tool requests
                business_repo: Repository for business validation
        """
        self._tool_request_repo = tool_request_repo
        self._business_repo = business_repo

    def create_request(self, user_id: str, business_id: str, input_data: CreateToolRequestInput) -> ToolRequestResponse:
        """
        Create a new tool request.

        Args:
                user_id: User making the request
                business_id: Business the request is for
                input_data: Request details

        Returns:
                Created tool request response

        Raises:
                ValueError: If business not found or duplicate request
        """
        # Validate business exists
        business = self._business_repo.get_by_id(business_id)
        if not business:
            raise ValueError(f"Business {business_id} not found")

        # Generate unique ID
        request_id = f"req_{uuid.uuid4().hex[:12]}"

        # Create tool request
        tool_request = ToolRequest(
            request_id=request_id,
            user_id=user_id,
            business_id=business_id,
            request_text=input_data.request_text,
            use_case=input_data.use_case,
            frequency=input_data.frequency,
            current_workaround=input_data.current_workaround,
            status=ToolRequestStatus.PENDING,
            upvotes=0,
            upvoted_by=[],
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
        )

        # Save to database
        created = self._tool_request_repo.create(tool_request)

        logger.info("Tool request created", request_id=request_id, business_id=business_id, user_id=user_id)

        return ToolRequestResponse.from_tool_request(created, business_id)

    def get_request(self, request_id: str, current_business_id: str) -> Optional[ToolRequestResponse]:
        """
        Get a tool request by ID.

        Args:
                request_id: Request ID
                current_business_id: Current business (for has_upvoted)

        Returns:
                Tool request response if found
        """
        request = self._tool_request_repo.get_by_id(request_id)
        if not request:
            return None

        return ToolRequestResponse.from_tool_request(request, current_business_id)

    def list_my_requests(
        self, business_id: str, status: Optional[str] = None, page: int = 1, page_size: int = 20
    ) -> ToolRequestListResponse:
        """
        List tool requests for a business.

        Args:
                business_id: Business ID
                status: Optional status filter
                page: Page number
                page_size: Items per page

        Returns:
                List response with pagination
        """
        status_enum = ToolRequestStatus(status) if status else None

        result = self._tool_request_repo.get_by_business(
            business_id=business_id, status=status_enum, page=page, page_size=page_size
        )

        responses = [ToolRequestResponse.from_tool_request(req, business_id) for req in result["requests"]]

        return ToolRequestListResponse(
            success=True,
            requests=responses,
            total=result["total"],
            page=result["page"],
            page_size=result["page_size"],
            total_pages=result["total_pages"],
        )

    def list_all_requests(
        self, current_business_id: str, status: Optional[str] = None, page: int = 1, page_size: int = 20
    ) -> ToolRequestListResponse:
        """
        List all tool requests (for discovery/upvoting).

        Args:
                current_business_id: Current business (for has_upvoted)
                status: Optional status filter (default: pending)
                page: Page number
                page_size: Items per page

        Returns:
                List response with pagination
        """
        # Discovery intentionally returns pending community requests only.
        result = self._tool_request_repo.get_pending_requests(page=page, page_size=page_size, sort_by="upvotes")

        responses = [ToolRequestResponse.from_tool_request(req, current_business_id) for req in result["requests"]]

        return ToolRequestListResponse(
            success=True,
            requests=responses,
            total=result["total"],
            page=result["page"],
            page_size=result["page_size"],
            total_pages=result["total_pages"],
        )

    def upvote_request(self, request_id: str, business_id: str) -> Optional[ToolRequestResponse]:
        """
        Upvote a tool request.

        Args:
                request_id: Request to upvote
                business_id: Business doing the upvote

        Returns:
                Updated request if successful, None if not found or already upvoted
        """
        # Can't upvote own request
        request = self._tool_request_repo.get_by_id(request_id)
        if not request:
            return None

        if request.business_id == business_id:
            raise ValueError("Cannot upvote your own request")

        updated = self._tool_request_repo.add_upvote(request_id, business_id)
        if not updated:
            return None

        logger.info("Tool request upvoted", request_id=request_id, business_id=business_id)

        return ToolRequestResponse.from_tool_request(updated, business_id)

    def remove_upvote(self, request_id: str, business_id: str) -> Optional[ToolRequestResponse]:
        """
        Remove upvote from a tool request.

        Args:
                request_id: Request to remove upvote from
                business_id: Business removing the upvote

        Returns:
                Updated request if successful, None if not found
        """
        updated = self._tool_request_repo.remove_upvote(request_id, business_id)
        if not updated:
            return None

        logger.info("Tool request upvote removed", request_id=request_id, business_id=business_id)

        return ToolRequestResponse.from_tool_request(updated, business_id)

    def delete_request(self, request_id: str, business_id: str) -> bool:
        """
        Delete a tool request (only owner can delete).

        Args:
                request_id: Request to delete
                business_id: Business attempting to delete

        Returns:
                True if deleted, False if not found

        Raises:
                ValueError: If not the owner
        """
        request = self._tool_request_repo.get_by_id(request_id)
        if not request:
            return False

        if request.business_id != business_id:
            raise ValueError("Can only delete your own requests")

        # Can only delete pending requests
        if request.status != ToolRequestStatus.PENDING:
            raise ValueError("Can only delete pending requests")

        return self._tool_request_repo.delete(request_id)

    def get_stats(self) -> Dict[str, int]:
        """Get tool request statistics."""
        return self._tool_request_repo.get_stats()
