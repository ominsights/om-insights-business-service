"""
Enrichment Configuration.

Settings and constants for the enrichment module.
"""

import os
from typing import Dict, List

# Import settings to ensure .env is loaded
try:
    from config.settings import get_settings
    _settings = get_settings()
    OPENAI_API_KEY = _settings.openai_api_key
    OPENAI_MODEL = _settings.openai_model
    ENRICHMENT_TIMEOUT_SECONDS = _settings.enrichment_timeout_seconds
    MAX_PAGES_TO_CRAWL = _settings.max_pages_to_crawl
    MAX_FILE_SIZE_MB = _settings.max_file_size_mb
    MAX_FILES_PER_BUSINESS = _settings.max_files_per_business
    FILE_STORAGE_TYPE = _settings.file_storage_type
    S3_BUCKET_NAME = _settings.s3_bucket_name
    LOCAL_UPLOAD_DIR = _settings.local_upload_dir
except Exception:
    # Fallback to environment variables if settings not available
    OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
    OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
    ENRICHMENT_TIMEOUT_SECONDS = int(os.getenv("ENRICHMENT_TIMEOUT_SECONDS", "300"))
    MAX_PAGES_TO_CRAWL = int(os.getenv("MAX_PAGES_TO_CRAWL", "5"))
    MAX_FILE_SIZE_MB = int(os.getenv("MAX_FILE_SIZE_MB", "10"))
    MAX_FILES_PER_BUSINESS = int(os.getenv("MAX_FILES_PER_BUSINESS", "5"))
    FILE_STORAGE_TYPE = os.getenv("FILE_STORAGE_TYPE", "local")
    S3_BUCKET_NAME = os.getenv("S3_BUCKET_NAME", "ominsights-documents")
    LOCAL_UPLOAD_DIR = os.getenv("LOCAL_UPLOAD_DIR", "./uploads/documents")

# ═══════════════════════════════════════════════════════════════════════════════
# Additional Configuration
# ═══════════════════════════════════════════════════════════════════════════════

CRAWL_TIMEOUT_SECONDS = int(os.getenv("CRAWL_TIMEOUT_SECONDS", "30"))
ALLOWED_FILE_TYPES = ["application/pdf", "image/png", "image/jpeg", "image/jpg"]


# ═══════════════════════════════════════════════════════════════════════════════
# Domain-Specific FAQ Templates
# ═══════════════════════════════════════════════════════════════════════════════

DOMAIN_FAQ_TEMPLATES: Dict[str, Dict[str, List[str]]] = {
    "hospitality": {
        "hotel": [
            "What is the check-in and check-out time?",
            "Is parking available?",
            "Do you have WiFi?",
            "Is breakfast included?",
            "Do you allow pets?",
            "What payment methods do you accept?",
            "Do you have room service?",
            "Is there a swimming pool?",
        ],
        "resort": [
            "What is the check-in and check-out time?",
            "What activities are available?",
            "Is there a spa?",
            "Are meals included?",
            "Do you have a kids club?",
            "Is airport transfer available?",
        ],
    },
    "food_beverage": {
        "cafe": [
            "What are your opening hours?",
            "Do you have WiFi?",
            "Do you take reservations?",
            "Do you have vegan options?",
            "Is there outdoor seating?",
            "Do you offer delivery?",
            "Do you have parking?",
        ],
        "restaurant": [
            "What are your opening hours?",
            "Do you take reservations?",
            "Do you have vegetarian options?",
            "Is there parking?",
            "Do you offer home delivery?",
            "What cuisines do you serve?",
            "Do you have a private dining area?",
        ],
        "bar": [
            "What are your opening hours?",
            "Do you serve food?",
            "Is there live music?",
            "Do you have happy hours?",
            "Is there a dress code?",
        ],
        "bakery": [
            "What are your opening hours?",
            "Do you take custom orders?",
            "Do you have eggless options?",
            "Do you deliver?",
            "How far in advance should I order?",
        ],
        "cloud_kitchen": [
            "What are your delivery hours?",
            "What areas do you deliver to?",
            "What is the minimum order?",
            "How long does delivery take?",
            "Do you have vegetarian options?",
        ],
    },
    "healthcare": {
        "clinic": [
            "What are your consultation hours?",
            "Do you accept walk-ins?",
            "What insurance do you accept?",
            "How do I book an appointment?",
            "Do you have emergency services?",
        ],
        "hospital": [
            "What are your visiting hours?",
            "Do you have emergency services?",
            "What insurance do you accept?",
            "How do I book an appointment?",
            "Do you have parking?",
        ],
        "pharmacy": [
            "What are your opening hours?",
            "Do you deliver medicines?",
            "Do you accept prescriptions online?",
            "Do you have a pharmacist available?",
        ],
        "diagnostic": [
            "What tests do you offer?",
            "Do I need an appointment?",
            "How long do results take?",
            "Do you offer home collection?",
            "What are your timings?",
        ],
    },
    "services": {
        "salon": [
            "What are your opening hours?",
            "Do I need an appointment?",
            "What services do you offer?",
            "Do you have parking?",
            "Do you offer bridal packages?",
        ],
        "spa": [
            "What are your opening hours?",
            "Do I need an appointment?",
            "What treatments do you offer?",
            "Do you have couple packages?",
            "Is there a cancellation policy?",
        ],
        "gym": [
            "What are your opening hours?",
            "Do you offer trial sessions?",
            "What equipment do you have?",
            "Do you have personal trainers?",
            "What are your membership plans?",
        ],
    },
    "retail": {
        "fashion": [
            "What are your opening hours?",
            "Do you have a return policy?",
            "Do you offer alterations?",
            "Do you have online shopping?",
            "Do you have parking?",
        ],
        "electronics": [
            "What are your opening hours?",
            "Do you offer warranty?",
            "Do you have EMI options?",
            "Do you offer installation?",
            "What brands do you carry?",
        ],
        "grocery": [
            "What are your opening hours?",
            "Do you deliver?",
            "What is the minimum order for delivery?",
            "Do you have organic products?",
        ],
    },
    "professional": {
        "consultant": [
            "What are your consultation hours?",
            "How do I book an appointment?",
            "What are your fees?",
            "Do you offer online consultations?",
        ],
        "legal": [
            "What are your consultation hours?",
            "What areas of law do you practice?",
            "How do I book an appointment?",
            "Do you offer free initial consultation?",
        ],
    },
}


# ═══════════════════════════════════════════════════════════════════════════════
# Important Page Keywords (for crawling)
# ═══════════════════════════════════════════════════════════════════════════════

IMPORTANT_PAGE_KEYWORDS = [
    "menu", "food", "services", "about", "contact",
    "rooms", "amenities", "facilities", "pricing", "rates",
    "gallery", "photos", "team", "hours", "location",
    "faq", "help", "support", "booking", "reservation",
]


# ═══════════════════════════════════════════════════════════════════════════════
# LLM Prompts (Contract v1.0.0)
# ═══════════════════════════════════════════════════════════════════════════════

DESCRIPTION_PROMPT = """Based on the following information about {business_name}, write a professional 2-3 sentence description.
Focus on what makes this business unique and what customers can expect.
Keep it concise, friendly, and informative.

Business Type: {domain} / {subdomain}

Information:
{context}

Write only the description, nothing else:"""


TAGLINE_PROMPT = """Create a short, catchy tagline (5-8 words) for this business.
It should capture the essence of what makes them special.

Business: {business_name}
Type: {domain} / {subdomain}
Description: {description}

Write only the tagline, nothing else:"""


SERVICES_PROMPT = """Extract all services offered by this business from the following information.
Return as a JSON array with objects containing these fields:
- "name": Service name (required)
- "description": Brief description (optional)
- "price": Number only, no currency symbol (optional, use null if unknown)
- "price_unit": e.g., "per night", "per session", "per hour" (optional)
- "category": For grouping, e.g., "Rooms", "Spa", "Food" (optional)

Business: {business_name}
Type: {domain} / {subdomain}

Information:
{context}

Return ONLY valid JSON array, no other text:"""


PRODUCTS_PROMPT = """Extract products/menu items sold by this business from the following information.
Return as a JSON array with objects containing these fields:
- "name": Product name (required)
- "description": Brief description (optional)
- "price": Number only, no currency symbol (optional, use null if unknown)
- "category": For grouping, e.g., "Pizza", "Beverages", "Electronics" (optional)
- "available": true/false (default true)

Business: {business_name}
Type: {domain} / {subdomain}

Information:
{context}

Return ONLY valid JSON array, no other text:"""


FAQ_PROMPT = """Based on the following business information, generate answers for these FAQs.
If the information is not available, provide a reasonable default answer based on the business type.

Business: {business_name}
Type: {domain} / {subdomain}

Information:
{context}

Questions to answer:
{questions}

Return as JSON array: [{{"question": "...", "answer": "..."}}]
Return ONLY valid JSON array, no other text:"""


MENU_PROMPT = """Extract menu items from the following information.
Return as a JSON array with objects containing "name", "description", "price", "category" fields.
Price should be a number (no currency symbol). If price is not available, use null.

Business: {business_name}

Information:
{context}

Return ONLY valid JSON array, no other text:"""


AMENITIES_PROMPT = """Extract all amenities and facilities offered by this business.
Return as a JSON array of strings.

Common amenities to look for:
- Free WiFi, Parking, AC, Power Backup
- Pool, Gym, Spa (for hotels)
- Outdoor Seating, Delivery, Takeaway (for restaurants)
- Card Payment, UPI (payment related)

Business: {business_name}
Type: {domain} / {subdomain}

Information:
{context}

Return ONLY valid JSON array of strings, no other text:"""


POLICIES_PROMPT = """Extract business policies from the following information.
Return as a JSON array with objects containing "title" and "description" fields.

Look for:
- Cancellation policy
- Return/refund policy
- Pet policy
- Guest policy
- Reservation policy

Business: {business_name}
Type: {domain} / {subdomain}

Information:
{context}

Return ONLY valid JSON array, no other text:"""


HIGHLIGHTS_PROMPT = """Extract 3-5 unique selling points or highlights about this business.
Return as a JSON array of short strings (each under 50 characters).

Examples:
- "5 minutes from HITEC City"
- "Open 24 hours"
- "Home delivery available"
- "Free parking"
- "Award-winning chef"

Business: {business_name}
Type: {domain} / {subdomain}

Information:
{context}

Return ONLY valid JSON array of strings, no other text:"""


# ═══════════════════════════════════════════════════════════════════════════════
# Default Payment Methods by Domain
# ═══════════════════════════════════════════════════════════════════════════════

DEFAULT_PAYMENT_METHODS = ["Cash", "Card", "UPI"]
