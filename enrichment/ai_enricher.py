"""
AI Content Enricher.

Uses OpenAI to generate business description, FAQs, and enhance data.
"""

import json
from typing import Optional, List, Dict, Any

from openai import AsyncOpenAI

from .models import (
    AIGeneratedData,
    FAQ,
    ServiceItem,
    MenuItem,
    CrawlResult,
    OperatingHours,
    ReviewsSummary,
    Photo,
)
from .config import (
    OPENAI_API_KEY,
    OPENAI_MODEL,
    DOMAIN_FAQ_TEMPLATES,
    DESCRIPTION_PROMPT,
    SERVICES_PROMPT,
    FAQ_PROMPT,
    MENU_PROMPT,
)

# Use shared_layer for logging and exceptions
from shared_layer.logging import StructuredLogger, log_operation
from shared_layer.exceptions import OmInsightsException

logger = StructuredLogger.get_logger("enrichment")


class AIEnricherException(OmInsightsException):
    """Exception raised during AI enrichment."""
    
    def __init__(
        self,
        message: str,
        error_code: Optional[str] = None,
        **kwargs
    ):
        """Initialize with optional error_code for API responses."""
        self.error_code = error_code
        super().__init__(message=message, **kwargs)


class AIEnricher:
    """
    Uses OpenAI to generate and enhance business content.
    """

    def __init__(self, api_key: Optional[str] = None, model: str = OPENAI_MODEL):
        """
        Initialize AI Enricher.

        Args:
            api_key: OpenAI API key (defaults to env var)
            model: OpenAI model to use
        """
        self.api_key = api_key or OPENAI_API_KEY
        self.model = model
        
        logger.info(
            "Initializing AI Enricher",
            component="AIEnricher",
            operation="init",
            has_api_key=bool(self.api_key),
            model=self.model
        )
        
        if not self.api_key:
            raise AIEnricherException(
                message="OpenAI API key is required",
                details={"hint": "Set OPENAI_API_KEY environment variable"},
                component="AIEnricher"
            )
        
        self.client = AsyncOpenAI(api_key=self.api_key)

    @log_operation(component="AIEnricher")
    async def generate_content(
        self,
        website_data: Optional[CrawlResult],
        google_data: Optional[CrawlResult],
        document_data: Optional[List[Dict]],
        domain: str,
        subdomain: str,
        business_name: str
    ) -> AIGeneratedData:
        """
        Generate AI content from crawled data.

        Args:
            website_data: Website crawl result
            google_data: Google Business parse result
            document_data: Parsed document data
            domain: Business domain
            subdomain: Business subdomain
            business_name: Business name

        Returns:
            AIGeneratedData with description, FAQs, etc.
        """
        result = AIGeneratedData()

        # Build context from all sources
        context = self._build_context(
            website_data, google_data, document_data,
            domain, subdomain, business_name
        )

        try:
            # Generate description
            logger.info(
                "Generating description",
                component="AIEnricher",
                operation="generate_description",
                domain=domain,
                subdomain=subdomain
            )
            result.description = await self._generate_description(
                context, business_name, domain, subdomain
            )
            result.confidence_scores["description"] = 0.9

            # Extract/enhance services
            logger.info(
                "Extracting services",
                component="AIEnricher",
                operation="extract_services",
                domain=domain
            )
            result.services = await self._extract_services(
                context, business_name, domain, subdomain
            )
            result.confidence_scores["services"] = 0.85

            # Extract menu items (if food/beverage)
            if domain == "food_beverage":
                logger.info(
                    "Extracting menu items",
                    component="AIEnricher",
                    operation="extract_menu",
                    domain=domain
                )
                result.menu_items = await self._extract_menu(context, business_name)
                result.confidence_scores["menu_items"] = 0.8

            # Generate FAQs
            logger.info(
                "Generating FAQs",
                component="AIEnricher",
                operation="generate_faqs",
                domain=domain
            )
            result.faqs = await self._generate_faqs(
                context, domain, subdomain, business_name
            )
            result.confidence_scores["faqs"] = 0.75

            # Extract hours from Google data
            if google_data and google_data.extracted_data:
                result.hours = self._parse_hours(google_data.extracted_data)
                result.confidence_scores["hours"] = 0.95

            # Extract photos
            result.photos = self._extract_photos(website_data, google_data)

            # Extract reviews summary
            if google_data and google_data.extracted_data:
                result.reviews_summary = self._parse_reviews(google_data.extracted_data)

            logger.info(
                "AI enrichment completed",
                component="AIEnricher",
                operation="enrichment_complete",
                domain=domain,
                subdomain=subdomain,
                has_description=bool(result.description),
                services_count=len(result.services),
                faqs_count=len(result.faqs)
            )

        except Exception as e:
            logger.error(
                "AI enrichment failed",
                component="AIEnricher",
                operation="enrichment_failed",
                error_type=type(e).__name__,
                error_message=str(e)[:200],
                domain=domain
            )
            raise AIEnricherException(
                message=f"AI enrichment failed: {str(e)[:200]}",
                details={"domain": domain, "subdomain": subdomain},
                component="AIEnricher",
                cause=e
            ) from e

        return result

    def _build_context(
        self,
        website_data: Optional[CrawlResult],
        google_data: Optional[CrawlResult],
        document_data: Optional[List[Dict]],
        domain: str,
        subdomain: str,
        business_name: str
    ) -> str:
        """Build context string from all sources."""
        parts = [
            f"Business: {business_name}",
            f"Type: {domain} / {subdomain}"
        ]

        if website_data and website_data.raw_content:
            # Limit website content
            content = website_data.raw_content[:8000]
            parts.append(f"\n--- WEBSITE CONTENT ---\n{content}")

        if google_data and google_data.raw_content:
            parts.append(f"\n--- GOOGLE BUSINESS DATA ---\n{google_data.raw_content}")

        if document_data:
            for doc in document_data:
                if doc.get("content"):
                    content = doc["content"][:3000]
                    parts.append(f"\n--- DOCUMENT: {doc.get('filename', 'unknown')} ---\n{content}")

        return "\n\n".join(parts)

    async def _generate_description(
        self,
        context: str,
        business_name: str,
        domain: str,
        subdomain: str
    ) -> str:
        """Generate business description using LLM."""
        prompt = DESCRIPTION_PROMPT.format(
            business_name=business_name,
            domain=domain,
            subdomain=subdomain,
            context=context[:6000]  # Limit context
        )

        response = await self._call_llm(prompt)
        return response.strip()

    async def _extract_services(
        self,
        context: str,
        business_name: str,
        domain: str,
        subdomain: str
    ) -> List[ServiceItem]:
        """Extract services/amenities from content."""
        prompt = SERVICES_PROMPT.format(
            business_name=business_name,
            domain=domain,
            subdomain=subdomain,
            context=context[:6000]
        )

        response = await self._call_llm(prompt)

        try:
            services_data = json.loads(response)
            return [ServiceItem(**s) for s in services_data if isinstance(s, dict)]
        except json.JSONDecodeError:
            logger.warning(
                "Failed to parse services JSON",
                component="AIEnricher",
                operation="parse_services_failed",
                response_preview=response[:100] if response else "empty"
            )
            return []

    async def _extract_menu(self, context: str, business_name: str) -> List[MenuItem]:
        """Extract menu items from content."""
        prompt = MENU_PROMPT.format(
            business_name=business_name,
            context=context[:6000]
        )

        response = await self._call_llm(prompt)

        try:
            menu_data = json.loads(response)
            return [MenuItem(**m) for m in menu_data if isinstance(m, dict)]
        except json.JSONDecodeError:
            logger.warning(
                "Failed to parse menu JSON",
                component="AIEnricher",
                operation="parse_menu_failed",
                response_preview=response[:100] if response else "empty"
            )
            return []

    async def _generate_faqs(
        self,
        context: str,
        domain: str,
        subdomain: str,
        business_name: str
    ) -> List[FAQ]:
        """Generate FAQs based on domain and extracted content."""
        # Get domain-specific questions
        template_questions = DOMAIN_FAQ_TEMPLATES.get(domain, {}).get(subdomain, [])
        
        if not template_questions:
            # Default questions
            template_questions = [
                "What are your opening hours?",
                "How can I contact you?",
                "Where are you located?",
                "What services do you offer?",
            ]

        prompt = FAQ_PROMPT.format(
            business_name=business_name,
            domain=domain,
            subdomain=subdomain,
            context=context[:6000],
            questions=json.dumps(template_questions)
        )

        response = await self._call_llm(prompt)

        try:
            faqs_data = json.loads(response)
            return [FAQ(**faq) for faq in faqs_data if isinstance(faq, dict)]
        except json.JSONDecodeError:
            logger.warning(
                "Failed to parse FAQs JSON",
                component="AIEnricher",
                operation="parse_faqs_failed",
                response_preview=response[:100] if response else "empty"
            )
            return []

    def _parse_hours(self, google_data: Dict[str, Any]) -> Optional[Dict[str, OperatingHours]]:
        """Parse operating hours from Google data."""
        raw_hours = google_data.get("hours")
        if not raw_hours:
            return None

        hours = {}
        days = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]

        for day in days:
            day_data = raw_hours.get(day, {})
            
            if day_data.get("is_24h"):
                hours[day] = OperatingHours(is_24h=True)
            elif day_data.get("raw"):
                # Try to parse raw time string
                hours[day] = OperatingHours(open="09:00", close="21:00")  # Default
            else:
                hours[day] = OperatingHours(open="09:00", close="18:00")

        return hours

    def _extract_photos(
        self,
        website_data: Optional[CrawlResult],
        google_data: Optional[CrawlResult]
    ) -> List[Photo]:
        """Extract photo URLs from sources."""
        photos = []

        # From Google
        if google_data and google_data.extracted_data:
            google_photos = google_data.extracted_data.get("photos", [])
            for url in google_photos[:5]:
                photos.append(Photo(url=url, source="google"))

        return photos

    def _parse_reviews(self, google_data: Dict[str, Any]) -> Optional[ReviewsSummary]:
        """Parse reviews summary from Google data."""
        rating = google_data.get("rating")
        reviews_count = google_data.get("reviews_count", 0)
        highlights = google_data.get("highlights", [])

        if rating or reviews_count:
            return ReviewsSummary(
                average_rating=rating,
                total_reviews=reviews_count,
                highlights=highlights
            )
        return None

    async def _call_llm(self, prompt: str) -> str:
        """Call OpenAI API."""
        try:
            response = await self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {
                        "role": "system",
                        "content": "You are a helpful assistant that extracts and generates business information. Always respond with valid JSON when asked for JSON output."
                    },
                    {"role": "user", "content": prompt}
                ],
                temperature=0.7,
                max_tokens=2000
            )
            return response.choices[0].message.content or ""
        except Exception as e:
            logger.error(
                "OpenAI API call failed",
                component="AIEnricher",
                operation="llm_call_failed",
                error_type=type(e).__name__,
                error_message=str(e)[:200],
                model=self.model
            )
            raise AIEnricherException(
                message=f"OpenAI API call failed: {str(e)[:200]}",
                details={"model": self.model, "error_type": type(e).__name__},
                component="AIEnricher",
                cause=e
            ) from e


# Convenience function
async def enrich_with_ai(
    website_data: Optional[CrawlResult],
    google_data: Optional[CrawlResult],
    document_data: Optional[List[Dict]],
    domain: str,
    subdomain: str,
    business_name: str,
    api_key: Optional[str] = None
) -> AIGeneratedData:
    """Generate AI content for a business."""
    enricher = AIEnricher(api_key=api_key)
    return await enricher.generate_content(
        website_data, google_data, document_data,
        domain, subdomain, business_name
    )
