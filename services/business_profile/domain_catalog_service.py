"""Domain catalog for business vertical selection.

This is the backend source of truth for the vertical/subdomain choices shown
during owner business registration. Keep this data-driven at the service/API
boundary; frontend code should consume the catalog endpoint rather than copying
these constants.
"""

from copy import deepcopy
from typing import Dict, List, Tuple


class UnsupportedRegistrationDomainError(ValueError):
    """Raised when registration receives a domain outside the launch catalog."""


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
]


def get_domain_catalog() -> Dict[str, List[Dict[str, object]]]:
    """Return the launch domain choices for owner registration."""
    return {"domains": deepcopy(DOMAIN_CATALOG)}


def normalize_registration_selection(
    domain: str | None,
    subdomain: str | None,
) -> Tuple[str, str]:
    """Normalize and validate the domain/subdomain pair accepted at registration."""
    domain_id = (domain or "").strip().lower()
    enabled_domain = next(
        (item for item in DOMAIN_CATALOG if item.get("id") == domain_id),
        None,
    )
    if not enabled_domain:
        raise UnsupportedRegistrationDomainError(
            "Legal Services is the only available registration domain right now"
        )

    subdomain_id = (subdomain or "").strip().lower()
    enabled_subdomain_ids = {
        str(item.get("id"))
        for item in (enabled_domain or {}).get("subdomains", [])
        if item.get("id")
    }
    if subdomain_id not in enabled_subdomain_ids:
        raise UnsupportedRegistrationDomainError(
            "Please select a supported Legal Services specialization"
        )

    return domain_id, subdomain_id
