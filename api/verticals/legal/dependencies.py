"""Legal vertical HTTP dependencies.

Only FastAPI-facing scope checks live here. Domain services and repositories are
wired in `services.verticals.legal.container` so workers and service registries
can use the same Legal graph without importing route-layer code.
"""

from dataclasses import dataclass
from typing import Any

from fastapi import Depends, HTTPException, status

from api.v1.auth.dependencies import get_current_user
from container import get_container
from services.verticals.legal.container import (
    LegalVerticalContainer,
    get_legal_container,
)

LEGAL_DOMAIN = "legal"


@dataclass(frozen=True)
class LegalScope:
    """Authenticated business-owner scope for Legal vertical routes."""

    user_id: str
    business_id: str
    user: dict[str, Any]


def get_legal_scope(
    current_user: dict[str, Any] = Depends(get_current_user),
) -> LegalScope:
    """Require an authenticated business profile whose domain is Legal."""
    business_id = current_user.get("business_id")
    if not business_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="A business profile is required to use the legal vertical",
        )

    profile = get_container().profile_service.get_profile(business_id)
    if not profile:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Business profile was not found",
        )

    if _profile_domain(profile) != LEGAL_DOMAIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Legal vertical is only available for legal businesses",
        )

    return LegalScope(
        user_id=current_user.get("sub") or current_user.get("user_id") or "",
        business_id=business_id,
        user=current_user,
    )


def _profile_domain(profile: Any) -> str | None:
    if isinstance(profile, dict):
        return profile.get("domain")
    return getattr(profile, "domain", None)


__all__ = [
    "LegalScope",
    "LegalVerticalContainer",
    "get_legal_container",
    "get_legal_scope",
]
