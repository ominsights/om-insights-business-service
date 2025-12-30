"""
Google Business Parser.

Extracts business info from Google search/maps results.
Best-effort approach - Google's HTML structure changes frequently.
"""

import re
from datetime import datetime
from typing import Optional, Dict, List, Any
import logging

import httpx
from bs4 import BeautifulSoup

from .models import CrawlResult, TaskStatus, OperatingHours, ReviewsSummary

logger = logging.getLogger(__name__)


class GoogleBusinessParser:
    """
    Parses Google Business information from search results page.
    Extracts hours, reviews, photos, and contact info.
    
    Note: This is a best-effort approach. Google's HTML structure
    changes frequently, so extraction may not always work.
    """

    def __init__(self, timeout: int = 30):
        self.timeout = timeout
        self.headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.5",
        }

    async def parse(self, url: str) -> CrawlResult:
        """
        Parse Google Business page and extract information.

        Args:
            url: Google search or maps URL

        Returns:
            CrawlResult with extracted business data
        """
        result = CrawlResult(
            url=url,
            status=TaskStatus.IN_PROGRESS,
            crawled_at=datetime.utcnow()
        )

        try:
            async with httpx.AsyncClient(
                timeout=self.timeout,
                follow_redirects=True
            ) as client:
                response = await client.get(url, headers=self.headers)
                response.raise_for_status()

                html = response.text
                soup = BeautifulSoup(html, "html.parser")

                # Extract structured data
                extracted = {
                    "hours": self._extract_hours(soup, html),
                    "rating": self._extract_rating(soup, html),
                    "reviews_count": self._extract_reviews_count(soup, html),
                    "address": self._extract_address(soup, html),
                    "phone": self._extract_phone(soup, html),
                    "photos": self._extract_photos(soup),
                    "highlights": self._extract_highlights(soup, html),
                    "business_type": self._extract_business_type(soup, html),
                }

                # Store both raw HTML summary and extracted data
                result.extracted_data = extracted
                result.raw_content = self._create_summary(extracted)
                result.status = TaskStatus.COMPLETED
                
                logger.info(f"Successfully parsed Google Business data from {url}")

        except httpx.TimeoutException:
            logger.error(f"Timeout parsing Google page {url}")
            result.status = TaskStatus.FAILED
            result.error = "Request timed out"
        except Exception as e:
            logger.error(f"Google parse failed for {url}: {e}")
            result.status = TaskStatus.FAILED
            result.error = str(e)

        return result

    def _extract_hours(self, soup: BeautifulSoup, html: str) -> Optional[Dict[str, Any]]:
        """Extract operating hours from Google Business."""
        hours = {}
        days = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
        
        # Try to find hours in various formats
        # Pattern 1: Look for day names followed by times
        for day in days:
            pattern = rf'{day}[:\s]+(\d{{1,2}}(?::\d{{2}})?\s*(?:am|pm|AM|PM)?\s*[-–]\s*\d{{1,2}}(?::\d{{2}})?\s*(?:am|pm|AM|PM)?)'
            match = re.search(pattern, html, re.IGNORECASE)
            if match:
                hours[day] = {"raw": match.group(1)}

        # Pattern 2: Look for "Open 24 hours"
        if re.search(r'open\s*24\s*hours', html, re.IGNORECASE):
            for day in days:
                hours[day] = {"is_24h": True}

        return hours if hours else None

    def _extract_rating(self, soup: BeautifulSoup, html: str) -> Optional[float]:
        """Extract average rating."""
        # Pattern: "4.5" or "4.5 stars" or "Rating: 4.5"
        patterns = [
            r'(\d\.\d)\s*(?:stars?|rating)',
            r'rating[:\s]+(\d\.\d)',
            r'(\d\.\d)\s*\(\d+\s*reviews?\)',
        ]
        
        for pattern in patterns:
            match = re.search(pattern, html, re.IGNORECASE)
            if match:
                try:
                    return float(match.group(1))
                except:
                    pass
        
        return None

    def _extract_reviews_count(self, soup: BeautifulSoup, html: str) -> int:
        """Extract total review count."""
        # Pattern: "(123 reviews)" or "123 reviews"
        patterns = [
            r'\((\d+(?:,\d+)?)\s*reviews?\)',
            r'(\d+(?:,\d+)?)\s*reviews?',
            r'(\d+(?:,\d+)?)\s*Google\s*reviews?',
        ]
        
        for pattern in patterns:
            match = re.search(pattern, html, re.IGNORECASE)
            if match:
                try:
                    return int(match.group(1).replace(",", ""))
                except:
                    pass
        
        return 0

    def _extract_address(self, soup: BeautifulSoup, html: str) -> Optional[str]:
        """Extract business address."""
        # Look for address patterns
        # Common patterns in Google results
        address_patterns = [
            r'Address[:\s]+([^<\n]+)',
            r'Located at[:\s]+([^<\n]+)',
        ]
        
        for pattern in address_patterns:
            match = re.search(pattern, html, re.IGNORECASE)
            if match:
                address = match.group(1).strip()
                if len(address) > 10:  # Reasonable address length
                    return address
        
        return None

    def _extract_phone(self, soup: BeautifulSoup, html: str) -> Optional[str]:
        """Extract phone number."""
        # Indian phone patterns
        patterns = [
            r'(?:\+91|91)?[\s-]?([6-9]\d{9})',  # Indian mobile
            r'(\d{2,4}[\s-]?\d{6,8})',  # Landline
        ]
        
        for pattern in patterns:
            match = re.search(pattern, html)
            if match:
                return match.group(1).strip()
        
        return None

    def _extract_photos(self, soup: BeautifulSoup) -> List[str]:
        """Extract photo URLs."""
        photos = []
        
        # Look for image tags with Google photo URLs
        for img in soup.find_all("img"):
            src = img.get("src", "") or img.get("data-src", "")
            if "googleusercontent" in src or "gstatic" in src:
                if src.startswith("http"):
                    photos.append(src)
        
        return photos[:10]  # Limit to 10 photos

    def _extract_highlights(self, soup: BeautifulSoup, html: str) -> List[str]:
        """Extract review highlights/keywords."""
        highlights = []
        
        # Common highlight patterns
        highlight_keywords = [
            "clean", "friendly", "great service", "good food", "nice ambiance",
            "parking", "wifi", "air conditioning", "outdoor seating",
            "family friendly", "pet friendly", "wheelchair accessible",
        ]
        
        html_lower = html.lower()
        for keyword in highlight_keywords:
            if keyword in html_lower:
                highlights.append(keyword.title())
        
        return highlights

    def _extract_business_type(self, soup: BeautifulSoup, html: str) -> Optional[str]:
        """Extract business type/category."""
        # Look for category patterns
        patterns = [
            r'(?:Category|Type)[:\s]+([^<\n,]+)',
        ]
        
        for pattern in patterns:
            match = re.search(pattern, html, re.IGNORECASE)
            if match:
                return match.group(1).strip()
        
        return None

    def _create_summary(self, extracted: Dict[str, Any]) -> str:
        """Create a text summary of extracted data."""
        lines = ["=== GOOGLE BUSINESS DATA ===\n"]
        
        if extracted.get("rating"):
            lines.append(f"Rating: {extracted['rating']}")
        
        if extracted.get("reviews_count"):
            lines.append(f"Reviews: {extracted['reviews_count']}")
        
        if extracted.get("address"):
            lines.append(f"Address: {extracted['address']}")
        
        if extracted.get("phone"):
            lines.append(f"Phone: {extracted['phone']}")
        
        if extracted.get("business_type"):
            lines.append(f"Type: {extracted['business_type']}")
        
        if extracted.get("hours"):
            lines.append("\nOperating Hours:")
            for day, info in extracted["hours"].items():
                if isinstance(info, dict):
                    if info.get("is_24h"):
                        lines.append(f"  {day.title()}: Open 24 hours")
                    elif info.get("raw"):
                        lines.append(f"  {day.title()}: {info['raw']}")
        
        if extracted.get("highlights"):
            lines.append(f"\nHighlights: {', '.join(extracted['highlights'])}")
        
        return "\n".join(lines)


# Convenience function
async def parse_google_business(url: str) -> CrawlResult:
    """Parse Google Business page and return results."""
    parser = GoogleBusinessParser()
    return await parser.parse(url)
