"""
Enrichment Orchestrator.

Coordinates all enrichment tasks for a business.
"""

import asyncio
from datetime import datetime
from typing import Optional, List, Dict, Any, Callable
import logging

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

logger = logging.getLogger(__name__)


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

        logger.info(f"Starting enrichment for business {business_id}")

        try:
            # Step 1: Crawl all sources in parallel
            website_result, google_result, docs_result = await self._crawl_sources(
                website_url, google_url, documents, result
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

            logger.info(f"Enrichment completed for business {business_id}")

        except Exception as e:
            logger.error(f"Enrichment failed for business {business_id}: {e}")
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
        result: EnrichmentResult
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
                logger.error(f"{task_name} task failed: {task_result}")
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

    def _run():
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            orchestrator = EnrichmentOrchestrator(on_complete=on_complete)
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
            logger.info(f"Background enrichment completed for {business_id}: {result.status.value}")
        except Exception as e:
            logger.error(f"Background enrichment failed for {business_id}: {e}")
        finally:
            loop.close()

    thread = threading.Thread(target=_run, daemon=True)
    thread.start()
    
    logger.info(f"Started background enrichment for {business_id}")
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
