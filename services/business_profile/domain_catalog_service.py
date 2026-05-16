"""Domain catalog for business vertical selection.

This is the backend source of truth for the vertical/subdomain choices shown
during owner business registration. Keep this data-driven at the service/API
boundary; frontend code should consume the catalog endpoint rather than copying
these constants.
"""

from copy import deepcopy
from typing import Dict, List, Optional, Tuple

DOMAIN_CATALOG: List[Dict[str, object]] = [
    {
        "id": "legal",
        "name": "Legal Services",
        "icon": "⚖️",
        "subdomains": [
            {"id": "general", "name": "General Practice"},
            {"id": "litigation", "name": "Litigation & Disputes"},
            {"id": "corporate", "name": "Corporate & Commercial"},
            {"id": "tax_advisory", "name": "Tax & Regulatory"},
        ],
    },
    {
        "id": "ca",
        "name": "Chartered Accountancy",
        "icon": "📊",
        "subdomains": [
            {"id": "general", "name": "General Practice"},
            {"id": "audit", "name": "Audit & Assurance"},
            {"id": "tax", "name": "Tax & GST"},
            {"id": "advisory", "name": "Accounting & Advisory"},
        ],
    },
    {
        "id": "consulting",
        "name": "Consulting",
        "icon": "💼",
        "subdomains": [
            {"id": "general", "name": "General Consulting"},
            {"id": "management", "name": "Management & Strategy"},
            {"id": "technology", "name": "Technology & HR"},
        ],
    },
]

SUBDOMAIN_ALIASES: Dict[str, Dict[str, str]] = {
    "legal": {
        "criminal": "litigation",
        "civil": "litigation",
        "family": "litigation",
        "property": "corporate",
        "ip": "corporate",
        "tax": "tax_advisory",
    },
    "ca": {
        "compliance": "audit",
        "gst": "tax",
        "accounting": "advisory",
    },
    "consulting": {
        "business": "management",
        "it": "technology",
        "hr": "technology",
    },
}

CATEGORY_MAPPING: Dict[str, Tuple[str, str]] = {
    "lawyer": ("legal", "general"),
    "advocate": ("legal", "litigation"),
    "law firm": ("legal", "general"),
    "legal consultant": ("legal", "corporate"),
    "corporate lawyer": ("legal", "corporate"),
    "litigation lawyer": ("legal", "litigation"),
    "criminal lawyer": ("legal", "litigation"),
    "civil lawyer": ("legal", "litigation"),
    "property lawyer": ("legal", "corporate"),
    "family lawyer": ("legal", "litigation"),
    "tax lawyer": ("legal", "tax_advisory"),
    "ip lawyer": ("legal", "corporate"),
    "legal": ("legal", "general"),
    "ca": ("ca", "general"),
    "chartered accountant": ("ca", "general"),
    "ca firm": ("ca", "general"),
    "tax consultant": ("ca", "tax"),
    "auditor": ("ca", "audit"),
    "accountant": ("ca", "advisory"),
    "gst consultant": ("ca", "tax"),
    "financial advisor": ("ca", "advisory"),
    "consultant": ("consulting", "general"),
    "management consultant": ("consulting", "management"),
    "business consultant": ("consulting", "management"),
}


def get_domain_catalog() -> Dict[str, List[Dict[str, object]]]:
    """Return a defensive copy of the domain catalog API payload."""
    return {"domains": deepcopy(DOMAIN_CATALOG)}


def normalize_subdomain(domain: Optional[str], subdomain: Optional[str]) -> str:
    """Return the canonical subdomain id for a domain."""
    domain_id = (domain or "all").strip().lower()
    subdomain_id = (subdomain or "general").strip().lower()
    return SUBDOMAIN_ALIASES.get(domain_id, {}).get(subdomain_id, subdomain_id)


def map_category(category: Optional[str]) -> Tuple[str, str]:
    """Map a legacy category label/id to domain and subdomain."""
    category_key = (category or "").strip().lower()
    if not category_key:
        return ("all", "general")
    return CATEGORY_MAPPING.get(category_key, ("all", "general"))
