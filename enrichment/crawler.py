"""
Website Crawler.

Crawls business websites and extracts relevant information.
Uses httpx for HTTP requests and BeautifulSoup for parsing.
"""

import asyncio
from datetime import datetime
from typing import Optional, List, Set
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from .models import CrawlResult, TaskStatus
from .config import CRAWL_TIMEOUT_SECONDS, MAX_PAGES_TO_CRAWL, IMPORTANT_PAGE_KEYWORDS

# Use shared_layer for logging and exceptions
from shared_layer.logging import StructuredLogger, log_operation
from shared_layer.exceptions import OmInsightsException

logger = StructuredLogger.get_logger("enrichment")


class CrawlerException(OmInsightsException):
    """Exception raised during website crawling."""
    pass


class WebsiteCrawler:
    """
    Crawls business websites and extracts relevant information.
    """

    def __init__(
        self,
        max_pages: int = MAX_PAGES_TO_CRAWL,
        timeout: int = CRAWL_TIMEOUT_SECONDS
    ):
        self.max_pages = max_pages
        self.timeout = timeout
        self.headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.5",
        }

    @log_operation(component="WebsiteCrawler")
    async def crawl(self, url: str) -> CrawlResult:
        """
        Crawl a website and extract business information.

        Args:
            url: Website URL to crawl

        Returns:
            CrawlResult with extracted content
        """
        result = CrawlResult(
            url=url,
            status=TaskStatus.IN_PROGRESS,
            crawled_at=datetime.utcnow()
        )

        # Safe domain for logging (no PII)
        url_domain = urlparse(url).netloc if url else "unknown"
        
        logger.info(
            "Starting website crawl",
            component="WebsiteCrawler",
            operation="crawl_start",
            url_domain=url_domain,
            max_pages=self.max_pages,
            timeout=self.timeout
        )

        try:
            async with httpx.AsyncClient(
                timeout=self.timeout,
                follow_redirects=True,
                verify=False  # Some business sites have SSL issues
            ) as client:
                # Crawl main page
                main_content, links = await self._fetch_page(client, url)

                if main_content:
                    result.raw_content = f"=== MAIN PAGE: {url} ===\n\n{main_content}"
                    result.pages_crawled = 1

                    # Find and crawl important subpages
                    important_links = self._find_important_pages(links, url)
                    
                    logger.debug(
                        "Found important subpages",
                        component="WebsiteCrawler",
                        subpages_found=len(important_links),
                        url_domain=url_domain
                    )
                    
                    for subpage_url in important_links[:self.max_pages - 1]:
                        try:
                            sub_content, _ = await self._fetch_page(client, subpage_url)
                            if sub_content:
                                result.raw_content += f"\n\n=== PAGE: {subpage_url} ===\n\n{sub_content}"
                                result.pages_crawled += 1
                        except Exception as e:
                            logger.warning(
                                "Failed to crawl subpage",
                                component="WebsiteCrawler",
                                operation="subpage_crawl_failed",
                                error_type=type(e).__name__,
                                url_domain=url_domain
                            )

                    result.status = TaskStatus.COMPLETED
                    logger.info(
                        "Website crawl completed",
                        component="WebsiteCrawler",
                        operation="crawl_complete",
                        pages_crawled=result.pages_crawled,
                        content_length=len(result.raw_content) if result.raw_content else 0,
                        url_domain=url_domain
                    )
                else:
                    result.status = TaskStatus.FAILED
                    result.error = "Failed to extract content from main page"
                    logger.error(
                        "Failed to extract content from main page",
                        component="WebsiteCrawler",
                        operation="crawl_failed",
                        url_domain=url_domain
                    )

        except httpx.TimeoutException:
            logger.error(
                "Website crawl timeout",
                component="WebsiteCrawler",
                operation="crawl_timeout",
                timeout_seconds=self.timeout,
                url_domain=url_domain
            )
            result.status = TaskStatus.FAILED
            result.error = "Request timed out"
        except Exception as e:
            logger.error(
                "Website crawl failed",
                component="WebsiteCrawler",
                operation="crawl_error",
                error_type=type(e).__name__,
                error_message=str(e)[:200],
                url_domain=url_domain
            )
            result.status = TaskStatus.FAILED
            result.error = str(e)

        return result

    async def _fetch_page(self, client: httpx.AsyncClient, url: str) -> tuple[Optional[str], List[str]]:
        """Fetch a single page and extract text content and links."""
        try:
            response = await client.get(url, headers=self.headers)
            response.raise_for_status()

            soup = BeautifulSoup(response.text, "html.parser")

            # Remove script and style elements
            for element in soup(["script", "style", "nav", "footer", "header", "aside"]):
                element.decompose()

            # Extract text content
            text = soup.get_text(separator="\n", strip=True)
            
            # Clean up whitespace
            lines = [line.strip() for line in text.splitlines() if line.strip()]
            text = "\n".join(lines)

            # Limit content length
            if len(text) > 10000:
                text = text[:10000] + "\n... [content truncated]"

            # Extract links
            links = []
            for a in soup.find_all("a", href=True):
                href = a["href"]
                full_url = urljoin(url, href)
                if self._is_same_domain(url, full_url):
                    links.append(full_url)

            return text, links

        except Exception as e:
            url_domain = urlparse(url).netloc if url else "unknown"
            logger.warning(
                "Failed to fetch page",
                component="WebsiteCrawler",
                operation="fetch_page_failed",
                error_type=type(e).__name__,
                url_domain=url_domain
            )
            return None, []

    def _find_important_pages(self, links: List[str], base_url: str) -> List[str]:
        """Find important subpages to crawl based on URL patterns."""
        important: Set[str] = set()
        
        for link in links:
            link_lower = link.lower()
            path = urlparse(link).path.lower()
            
            for keyword in IMPORTANT_PAGE_KEYWORDS:
                if keyword in path or keyword in link_lower:
                    important.add(link)
                    break

        return list(important)

    def _is_same_domain(self, base_url: str, url: str) -> bool:
        """Check if URL is on the same domain as base URL."""
        try:
            base_domain = urlparse(base_url).netloc
            url_domain = urlparse(url).netloc
            return base_domain == url_domain
        except:
            return False


# Convenience function
async def crawl_website(url: str) -> CrawlResult:
    """Crawl a website and return results."""
    crawler = WebsiteCrawler()
    return await crawler.crawl(url)
