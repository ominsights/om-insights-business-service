"""
Enrichment Service.

Manages business enrichment workflow - triggering, tracking, and saving results.
"""

import sys
sys.path.insert(0, '..')

from datetime import datetime
from typing import Optional, List, Dict, Any

from models.business import Business, BusinessStatus
from repositories.business_repository import BusinessRepository
from enrichment.models import (
    EnrichmentStatus,
    EnrichmentResult,
    EnrichmentProgress,
    AIGeneratedData,
    VerifiedData,
    UploadedDocument,
)
from enrichment.orchestrator import run_enrichment_background, EnrichmentOrchestrator
from enrichment.file_storage import get_file_storage
from shared_layer.logging import StructuredLogger, log_operation
from shared_layer.exceptions import OmInsightsException

logger = StructuredLogger.get_logger("business-service")


class EnrichmentServiceException(OmInsightsException):
    """Exception raised during enrichment service operations."""
    pass


class EnrichmentService:
    """
    Service for managing business enrichment.
    
    Handles:
    - Triggering enrichment after registration
    - Tracking enrichment progress
    - Saving enrichment results
    - Managing verified data submission
    """

    def __init__(self, business_repo: BusinessRepository):
        """Initialize with dependencies."""
        self._business_repo = business_repo
        self._file_storage = get_file_storage()

    @log_operation(component="EnrichmentService")
    def trigger_enrichment(
        self,
        business_id: str,
        website_url: Optional[str] = None,
        google_url: Optional[str] = None,
        documents: Optional[List[Dict[str, Any]]] = None,
    ) -> bool:
        """
        Trigger enrichment for a business.
        
        Updates business status to ENRICHING and starts background enrichment.

        Args:
            business_id: Business to enrich
            website_url: Website URL to crawl
            google_url: Google Business URL
            documents: Uploaded document metadata

        Returns:
            True if enrichment started, False otherwise
        """
        # Get business
        business = self._business_repo.get_by_id(business_id)
        if not business:
            logger.error(
                "Business not found for enrichment",
                component="EnrichmentService",
                operation="trigger_enrichment_failed",
                business_id=business_id
            )
            return False

        # Update status to enriching
        enrichment_data = {
            "status": "enriching",
            "enrichment": {
                "status": EnrichmentStatus.IN_PROGRESS.value,
                "started_at": datetime.utcnow(),
                "completed_at": None,
                "error": None,
                "progress": {
                    "website_crawl": "pending",
                    "google_parse": "pending",
                    "document_parse": "pending",
                    "ai_generation": "pending",
                },
                "ai_data": None,
                "crawl_results": {},
            },
            "data_sources": {
                "website_url": website_url,
                "google_business_url": google_url,
                "documents": documents or [],
            },
        }

        self._business_repo.update(business_id, enrichment_data)
        
        logger.info(
            "Starting enrichment",
            component="EnrichmentService",
            operation="trigger_enrichment",
            business_id=business_id,
            has_website_url=bool(website_url),
            has_google_url=bool(google_url),
            documents_count=len(documents) if documents else 0,
        )

        # Start background enrichment
        run_enrichment_background(
            business_id=business_id,
            website_url=website_url,
            google_url=google_url,
            documents=documents,
            domain=business.domain,
            subdomain=business.subdomain,
            business_name=business.business_name,
            on_complete=self._on_enrichment_complete,
        )

        return True

    def _on_enrichment_complete(self, business_id: str, result: EnrichmentResult):
        """Callback when enrichment completes."""
        try:
            # Prepare update data
            update_data = {
                "enrichment": result.to_dict(),
                "updated_at": datetime.utcnow(),
            }

            # Update status based on result
            if result.status == EnrichmentStatus.COMPLETED:
                update_data["status"] = "pending_review"
                logger.info(
                    "Enrichment completed",
                    component="EnrichmentService",
                    operation="enrichment_complete",
                    business_id=business_id
                )
            else:
                update_data["status"] = "draft"  # Allow retry
                logger.error(
                    "Enrichment failed",
                    component="EnrichmentService",
                    operation="enrichment_failed",
                    business_id=business_id,
                    error=result.error[:200] if result.error else None
                )

            self._business_repo.update(business_id, update_data)

        except Exception as e:
            logger.error(
                "Failed to save enrichment result",
                component="EnrichmentService",
                operation="save_result_failed",
                business_id=business_id,
                error_type=type(e).__name__,
                error_message=str(e)[:200]
            )

    @log_operation(component="EnrichmentService")
    def get_enrichment_status(self, business_id: str) -> Optional[Dict[str, Any]]:
        """
        Get enrichment status and data for a business.

        Args:
            business_id: Business ID

        Returns:
            Enrichment data or None if not found
        """
        business = self._business_repo.get_by_id(business_id)
        if not business:
            return None

        # Get raw business document for enrichment data
        doc = self._business_repo._mongodb.find_one(
            self._business_repo._collection,
            {"_id": business_id}
        )

        if not doc:
            return None

        enrichment = doc.get("enrichment", {})
        data_sources = doc.get("data_sources", {})
        
        # Get progress with proper structure for frontend
        raw_progress = enrichment.get("progress", {})
        progress = {}
        for key in ["website_crawl", "google_parse", "document_parse", "ai_generation"]:
            status_value = raw_progress.get(key, "pending")
            # Ensure each progress item has a status field for frontend compatibility
            if isinstance(status_value, dict):
                progress[key] = status_value
            else:
                progress[key] = {"status": status_value}

        logger.info(
            "Returning enrichment status",
            component="EnrichmentService",
            operation="get_enrichment_status",
            business_id=business_id,
            status=enrichment.get("status", "pending"),
            progress=progress
        )

        return {
            "status": enrichment.get("status", "pending"),
            "started_at": enrichment.get("started_at"),
            "completed_at": enrichment.get("completed_at"),
            "error": enrichment.get("error"),
            "progress": progress,
            "ai_data": enrichment.get("ai_data"),
            "sources": {
                "website": {
                    "url": data_sources.get("website_url"),
                    **enrichment.get("crawl_results", {}).get("website", {})
                },
                "google": {
                    "url": data_sources.get("google_business_url"),
                    **enrichment.get("crawl_results", {}).get("google", {})
                },
                "documents": data_sources.get("documents", []),
            },
        }

    @log_operation(component="EnrichmentService")
    def submit_verified_data(
        self,
        business_id: str,
        verified_data: Dict[str, Any],
    ) -> Optional[Dict[str, Any]]:
        """
        Submit user-verified enrichment data.
        
        Saves the verified data and updates status to VERIFIED.

        Args:
            business_id: Business ID
            verified_data: User-reviewed and edited data

        Returns:
            Updated business data or None if failed
        """
        business = self._business_repo.get_by_id(business_id)
        if not business:
            logger.error(
                "Business not found for verification",
                component="EnrichmentService",
                operation="submit_verified_failed",
                business_id=business_id
            )
            return None

        # Prepare verified data
        verified = {
            "description": verified_data.get("description"),
            "hours": verified_data.get("hours"),
            "services": verified_data.get("services", []),
            "menu_items": verified_data.get("menu_items", []),
            "faqs": verified_data.get("faqs", []),
            "photos": verified_data.get("photos", []),
            "verified_at": datetime.utcnow(),
        }

        # Update business
        update_data = {
            "verified_data": verified,
            "status": "verified",
            "updated_at": datetime.utcnow(),
        }

        result = self._business_repo.update(business_id, update_data)

        if result:
            logger.info(
                "Verified data submitted",
                component="EnrichmentService",
                operation="submit_verified_complete",
                business_id=business_id
            )
            return {
                "business_id": business_id,
                "status": "verified",
                "verified_at": verified["verified_at"],
            }

        return None

    @log_operation(component="EnrichmentService")
    def go_live(self, business_id: str) -> Optional[Dict[str, Any]]:
        """
        Activate a business (change status to LIVE).

        Args:
            business_id: Business ID

        Returns:
            Updated business data or None if failed
        """
        business = self._business_repo.get_by_id(business_id)
        if not business:
            logger.error(
                "Business not found for go-live",
                component="EnrichmentService",
                operation="go_live_failed",
                business_id=business_id
            )
            return None

        # Check if business has verified data
        doc = self._business_repo._mongodb.find_one(
            self._business_repo._collection,
            {"_id": business_id}
        )

        if not doc or not doc.get("verified_data"):
            logger.error(
                "Business has no verified data",
                component="EnrichmentService",
                operation="go_live_failed",
                business_id=business_id
            )
            return None

        # Update status to live
        now = datetime.utcnow()
        update_data = {
            "status": "live",
            "activated_at": now,
            "updated_at": now,
        }

        result = self._business_repo.update(business_id, update_data)

        if result:
            logger.info(
                "Business is now live",
                component="EnrichmentService",
                operation="go_live_complete",
                business_id=business_id
            )
            return {
                "business_id": business_id,
                "status": "live",
                "activated_at": now,
                "whatsapp_number": business.contact.whatsapp,
            }

        return None

    @log_operation(component="EnrichmentService")
    async def upload_document(
        self,
        business_id: str,
        file_content: bytes,
        filename: str,
        content_type: str,
    ) -> UploadedDocument:
        """
        Upload a document for a business.

        Args:
            business_id: Business ID
            file_content: File content
            filename: Original filename
            content_type: MIME type

        Returns:
            UploadedDocument with metadata
        """
        document = await self._file_storage.upload_file(
            file_content=file_content,
            filename=filename,
            content_type=content_type,
            business_id=business_id,
        )

        logger.info(
            "Document uploaded",
            component="EnrichmentService",
            operation="upload_document_complete",
            business_id=business_id,
            document_id=document.document_id,
            content_type=content_type,
            size_bytes=document.size_bytes
        )

        return document

    @log_operation(component="EnrichmentService")
    def retry_enrichment(self, business_id: str) -> bool:
        """
        Retry failed enrichment for a business.

        Args:
            business_id: Business ID

        Returns:
            True if retry started, False otherwise
        """
        # Get business and data sources
        doc = self._business_repo._mongodb.find_one(
            self._business_repo._collection,
            {"_id": business_id}
        )

        if not doc:
            return False

        data_sources = doc.get("data_sources", {})

        return self.trigger_enrichment(
            business_id=business_id,
            website_url=data_sources.get("website_url"),
            google_url=data_sources.get("google_business_url"),
            documents=data_sources.get("documents"),
        )
