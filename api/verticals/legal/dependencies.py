"""Legal vertical dependency wiring and scope guard."""

from dataclasses import dataclass
from typing import Any

from fastapi import Depends, HTTPException, status

from api.v1.auth.dependencies import get_current_user
from container import get_container

from .repository import LegalMatterRepository
from .service import LegalMatterService


@dataclass(frozen=True)
class LegalScope:
    business_id: str
    user: dict[str, Any]


class LegalVerticalContainer:
    """Small vertical-local container backed by core Business Service adapters."""

    def __init__(self):
        core = get_container()
        self.repository = LegalMatterRepository(core.mongodb)
        self.service = LegalMatterService(
            self.repository,
            core.document_repo,
            core.project_repo,
        )


_legal_container: LegalVerticalContainer | None = None


def get_legal_container() -> LegalVerticalContainer:
    global _legal_container
    if _legal_container is None:
        _legal_container = LegalVerticalContainer()
    return _legal_container


async def get_legal_scope(current_user: dict[str, Any] = Depends(get_current_user)) -> LegalScope:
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

    if _profile_domain(profile) != "legal":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Legal vertical is only available for legal businesses",
        )

    return LegalScope(business_id=business_id, user=current_user)


def _profile_domain(profile: Any) -> str | None:
    if isinstance(profile, dict):
        return profile.get("domain")
    return getattr(profile, "domain", None)
