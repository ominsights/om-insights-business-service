"""
Enrichment Orchestrator.

Coordinates all enrichment tasks for a business.
"""

import asyncio
from datetime import datetime
from typing import Optional, List, Dict, Any, Callable

from .models import (
    EnrichmentStatus,
    TaskStatus,
    EnrichmentResult,
    EnrichmentProgress,
    AIGeneratedData,
    CrawlResult,
)
from .crawler import WebsiteCrawler
from .google_parser import GoogleBusinessParser
from .document_parser import DocumentParser
from .ai_enricher import AIEnricher

# Use shared_layer for logging and exceptions
from shared_layer.logging import StructuredLogger, log_operation
from shared_layer.exceptions import OmInsightsException

logger = StructuredLogger.get_logger("enrichment")


class OrchestratorException(OmInsightsException):
    """Exception raised during enrichment orchestration."""
    pass


class EnrichmentOrchestrator:
    """
    Orchestrates the enrichment process for a business.

    Flow:
    1. Crawl website (parallel)
    2. Parse Google Business (parallel)
    3. Parse uploaded documents (parallel)
    4. Generate AI content (after all sources collected)
    5. Save results via callback
    """

    def __init__(
        self,
        website_crawler: Optional[WebsiteCrawler] = None,
        google_parser: Optional[GoogleBusinessParser] = None,
        document_parser: Optional[DocumentParser] = None,
        ai_enricher: Optional[AIEnricher] = None,
        on_progress: Optional[Callable[[str, EnrichmentProgress], None]] = None,
        on_complete: Optional[Callable[[str, EnrichmentResult], None]] = None,
    ):
        """
        Initialize orchestrator with optional custom components.

        Args:
            website_crawler: Custom website crawler
            google_parser: Custom Google parser
            document_parser: Custom document parser
            ai_enricher: Custom AI enricher
            on_progress: Callback for progress updates
            on_complete: Callback when enrichment completes
        """
        self.website_crawler = website_crawler or WebsiteCrawler()
        self.google_parser = google_parser or GoogleBusinessParser()
        self.document_parser = document_parser or DocumentParser()
        self.ai_enricher = ai_enricher  # Created lazily if needed
        self.on_progress = on_progress
        self.on_complete = on_complete

    @log_operation(component="EnrichmentOrchestrator")
    async def enrich_business(
        self,
        business_id: str,
        website_url: Optional[str],
        google_url: Optional[str],
        documents: Optional[List[Dict[str, Any]]],
        domain: str,
        subdomain: str,
        business_name: str,
    ) -> EnrichmentResult:
        """
        Main enrichment entry point.
        Runs all enrichment tasks and returns consolidated result.

        Args:
            business_id: Unique business identifier
            website_url: Business website URL
            google_url: Google Business URL
            documents: List of uploaded document metadata
            domain: Business domain (e.g., "food_beverage")
            subdomain: Business subdomain (e.g., "cafe")
            business_name: Business display name

        Returns:
            EnrichmentResult with all gathered data
        """
        result = EnrichmentResult(
            status=EnrichmentStatus.IN_PROGRESS,
            started_at=datetime.utcnow(),
            progress=EnrichmentProgress()
        )

        logger.info(
            "Starting enrichment",
            component="EnrichmentOrchestrator",
            operation="enrichment_start",
            business_id=business_id,
            domain=domain,
            subdomain=subdomain,
            has_website_url=bool(website_url),
            has_google_url=bool(google_url),
            documents_count=len(documents) if documents else 0
        )

        try:
            # Step 1: Crawl all sources in parallel
            website_result, google_result, docs_result = await self._crawl_sources(
                website_url, google_url, documents, result, business_id
            )

            # Update progress callback
            if self.on_progress:
                self.on_progress(business_id, result.progress)

            # Step 2: Generate AI content
            result.progress.ai_generation = TaskStatus.IN_PROGRESS
            
            if self.on_progress:
                self.on_progress(business_id, result.progress)

            # Create AI enricher if not provided
            if not self.ai_enricher:
                self.ai_enricher = AIEnricher()

            ai_data = await self.ai_enricher.generate_content(
                website_data=website_result,
                google_data=google_result,
                document_data=docs_result,
                domain=domain,
                subdomain=subdomain,
                business_name=business_name
            )

            result.ai_data = ai_data
            result.progress.ai_generation = TaskStatus.COMPLETED

            # Mark as completed
            result.status = EnrichmentStatus.COMPLETED
            result.completed_at = datetime.utcnow()

            logger.info(
                "Enrichment completed",
                component="EnrichmentOrchestrator",
                operation="enrichment_complete",
                business_id=business_id,
                domain=domain,
                status=result.status.value
            )

        except Exception as e:
            logger.error(
                "Enrichment failed",
                component="EnrichmentOrchestrator",
                operation="enrichment_failed",
                business_id=business_id,
                error_type=type(e).__name__,
                error_message=str(e)[:200]
            )
            result.status = EnrichmentStatus.FAILED
            result.error = str(e)
            result.progress.ai_generation = TaskStatus.FAILED

        # Call completion callback
        if self.on_complete:
            self.on_complete(business_id, result)

        return result

    async def _crawl_sources(
        self,
        website_url: Optional[str],
        google_url: Optional[str],
        documents: Optional[List[Dict[str, Any]]],
        result: EnrichmentResult,
        business_id: str
    ) -> tuple[Optional[CrawlResult], Optional[CrawlResult], Optional[List[Dict]]]:
        """Crawl all data sources in parallel."""
        
        # Create tasks
        tasks = []
        task_names = []

        if website_url:
            tasks.append(self._crawl_website(website_url))
            task_names.append("website")
            result.progress.website_crawl = TaskStatus.IN_PROGRESS
        else:
            result.progress.website_crawl = TaskStatus.SKIPPED

        if google_url:
            tasks.append(self._parse_google(google_url))
            task_names.append("google")
            result.progress.google_parse = TaskStatus.IN_PROGRESS
        else:
            result.progress.google_parse = TaskStatus.SKIPPED

        if documents:
            tasks.append(self._parse_documents(documents))
            task_names.append("documents")
            result.progress.document_parse = TaskStatus.IN_PROGRESS
        else:
            result.progress.document_parse = TaskStatus.SKIPPED

        logger.debug(
            "Starting parallel crawl tasks",
            component="EnrichmentOrchestrator",
            operation="crawl_sources_start",
            business_id=business_id,
            task_count=len(tasks),
            tasks=task_names
        )

        # Run all tasks in parallel
        if tasks:
            results = await asyncio.gather(*tasks, return_exceptions=True)
        else:
            results = []

        # Process results
        website_result = None
        google_result = None
        docs_result = None

        for i, task_result in enumerate(results):
            task_name = task_names[i]

            if isinstance(task_result, Exception):
                logger.error(
                    "Crawl task failed",
                    component="EnrichmentOrchestrator",
                    operation="crawl_task_failed",
                    business_id=business_id,
                    task_name=task_name,
                    error_type=type(task_result).__name__,
                    error_message=str(task_result)[:200]
                )
                if task_name == "website":
                    result.progress.website_crawl = TaskStatus.FAILED
                elif task_name == "google":
                    result.progress.google_parse = TaskStatus.FAILED
                elif task_name == "documents":
                    result.progress.document_parse = TaskStatus.FAILED
            else:
                if task_name == "website":
                    website_result = task_result
                    result.progress.website_crawl = self._get_task_status(task_result)
                    result.crawl_results["website"] = {
                        "url": website_url,
                        "status": result.progress.website_crawl.value,
                        "pages_crawled": task_result.pages_crawled if task_result else 0,
                        "crawled_at": task_result.crawled_at.isoformat() if task_result and task_result.crawled_at else None
                    }
                elif task_name == "google":
                    google_result = task_result
                    result.progress.google_parse = self._get_task_status(task_result)
                    result.crawl_results["google"] = {
                        "url": google_url,
                        "status": result.progress.google_parse.value,
                        "parsed_at": task_result.crawled_at.isoformat() if task_result and task_result.crawled_at else None
                    }
                elif task_name == "documents":
                    docs_result = task_result
                    result.progress.document_parse = TaskStatus.COMPLETED
                    result.crawl_results["documents"] = task_result

        logger.info(
            "Crawl sources completed",
            component="EnrichmentOrchestrator",
            operation="crawl_sources_complete",
            business_id=business_id,
            website_status=result.progress.website_crawl.value,
            google_status=result.progress.google_parse.value,
            documents_status=result.progress.document_parse.value
        )

        return website_result, google_result, docs_result

    async def _crawl_website(self, url: str) -> CrawlResult:
        """Crawl website and extract content."""
        return await self.website_crawler.crawl(url)

    async def _parse_google(self, url: str) -> CrawlResult:
        """Parse Google Business page."""
        return await self.google_parser.parse(url)

    async def _parse_documents(self, documents: List[Dict[str, Any]]) -> List[Dict]:
        """Parse uploaded documents."""
        return await self.document_parser.parse_all(documents)

    def _get_task_status(self, result: Optional[CrawlResult]) -> TaskStatus:
        """Get task status from crawl result."""
        if result is None:
            return TaskStatus.SKIPPED
        return result.status


# ═══════════════════════════════════════════════════════════════════════════════
# Background Task Runner
# ═══════════════════════════════════════════════════════════════════════════════

def run_enrichment_background(
    business_id: str,
    website_url: Optional[str],
    google_url: Optional[str],
    documents: Optional[List[Dict[str, Any]]],
    domain: str,
    subdomain: str,
    business_name: str,
    on_complete: Optional[Callable[[str, EnrichmentResult], None]] = None,
):
    """
    Run enrichment in a background thread.
    
    This is a simple approach for MVP - no external dependencies like Celery.
    For production scale, consider using Celery with Redis.

    Args:
        business_id: Business identifier
        website_url: Website URL to crawl
        google_url: Google Business URL
        documents: Uploaded documents
        domain: Business domain
        subdomain: Business subdomain
        business_name: Business name
        on_complete: Callback when enrichment completes
    """
    import threading
    from urllib.parse import urlparse

    # Log safe URL domains (no full URLs which might contain PII)
    website_domain = urlparse(website_url).netloc if website_url else None
    google_domain = urlparse(google_url).netloc if google_url else None

    def _run():
        logger.info(
            "Background thread started",
            component="EnrichmentOrchestrator",
            operation="background_thread_start",
            business_id=business_id,
            website_domain=website_domain,
            google_domain=google_domain,
            domain=domain,
            subdomain=subdomain
        )
        
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            logger.info(
                "Creating orchestrator",
                component="EnrichmentOrchestrator",
                operation="create_orchestrator",
                business_id=business_id
            )
            
            orchestrator = EnrichmentOrchestrator(on_complete=on_complete)
            
            logger.info(
                "Starting enrichment",
                component="EnrichmentOrchestrator",
                operation="start_enrichment",
                business_id=business_id
            )
            
            result = loop.run_until_complete(
                orchestrator.enrich_business(
                    business_id=business_id,
                    website_url=website_url,
                    google_url=google_url,
                    documents=documents,
                    domain=domain,
                    subdomain=subdomain,
                    business_name=business_name,
                )
            )
            logger.info(
                "Background enrichment completed",
                component="EnrichmentOrchestrator",
                operation="background_complete",
                business_id=business_id,
                status=result.status.value,
                has_ai_data=bool(result.ai_data),
                error=result.error[:100] if result.error else None
            )
        except Exception as e:
            import traceback
            logger.error(
                "Background enrichment failed",
                component="EnrichmentOrchestrator",
                operation="background_failed",
                business_id=business_id,
                error_type=type(e).__name__,
                error_message=str(e)[:200],
                traceback=traceback.format_exc()[:500]
            )
        finally:
            loop.close()
            logger.info(
                "Background thread finished",
                component="EnrichmentOrchestrator",
                operation="background_thread_end",
                business_id=business_id
            )

    thread = threading.Thread(target=_run, daemon=True)
    thread.start()
    
    logger.info(
        "Started background enrichment",
        component="EnrichmentOrchestrator",
        operation="background_start",
        business_id=business_id,
        domain=domain,
        website_domain=website_domain,
        google_domain=google_domain
    )
    return thread


# Convenience function for direct async usage
async def enrich_business(
    business_id: str,
    website_url: Optional[str],
    google_url: Optional[str],
    documents: Optional[List[Dict[str, Any]]],
    domain: str,
    subdomain: str,
    business_name: str,
) -> EnrichmentResult:
    """Run enrichment synchronously (for testing or direct use)."""
    orchestrator = EnrichmentOrchestrator()
    return await orchestrator.enrich_business(
        business_id=business_id,
        website_url=website_url,
        google_url=google_url,
        documents=documents,
        domain=domain,
        subdomain=subdomain,
        business_name=business_name,
    )
