"""Legal provider warning models.

Provider warnings are small reusable DTOs that travel with eCourts and Indian
Kanoon import, authority, and sync responses.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from models.verticals.legal.enums import LegalProviderTrustState


class LegalProviderWarning(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, use_enum_values=True)

    code: str = Field(min_length=1, max_length=120)
    message: str = Field(min_length=1, max_length=500)
    field: str | None = Field(default=None, max_length=160)
    trust_state: LegalProviderTrustState = LegalProviderTrustState.cannot_determine
