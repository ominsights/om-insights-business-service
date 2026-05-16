"""Legal authority and citation models.

These models are for case-law/provider authority results and should not be mixed
with matter registry or hearing-readiness response contracts.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from models.verticals.legal.enums import LegalProviderSource, LegalProviderTrustState
from models.verticals.legal.providers import LegalProviderWarning

class LegalAuthoritySearchResult(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, use_enum_values=True)

    provider: LegalProviderSource = LegalProviderSource.indian_kanoon
    document_id: str = Field(min_length=1, max_length=120)
    title: str = Field(min_length=1, max_length=500)
    headline: str | None = Field(default=None, max_length=2000)
    docsource: str | None = Field(default=None, max_length=240)
    court: str | None = Field(default=None, max_length=240)
    date: str | None = Field(default=None, max_length=40)
    citations: list[str] = Field(default_factory=list)
    url: str | None = Field(default=None, max_length=2000)
    trust_state: LegalProviderTrustState = (
        LegalProviderTrustState.ai_extracted_needs_review
    )
    source_warnings: list[LegalProviderWarning] = Field(default_factory=list)

class LegalAuthorityFragment(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, use_enum_values=True)

    provider: LegalProviderSource = LegalProviderSource.indian_kanoon
    document_id: str = Field(min_length=1, max_length=120)
    title: str | None = Field(default=None, max_length=500)
    query: str | None = Field(default=None, max_length=500)
    headline: str | None = Field(default=None, max_length=4000)
    fragment_html: str | None = Field(default=None, max_length=20000)
    trust_state: LegalProviderTrustState = (
        LegalProviderTrustState.ai_extracted_needs_review
    )
    source_warnings: list[LegalProviderWarning] = Field(default_factory=list)

class LegalCitationCandidate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, use_enum_values=True)

    provider: LegalProviderSource = LegalProviderSource.indian_kanoon
    citation: str | None = Field(default=None, max_length=240)
    title: str | None = Field(default=None, max_length=500)
    document_id: str | None = Field(default=None, max_length=120)
    court: str | None = Field(default=None, max_length=240)
    date: str | None = Field(default=None, max_length=40)
    source_ref: str | None = Field(default=None, max_length=240)
    trust_state: LegalProviderTrustState = LegalProviderTrustState.cannot_determine
    source_warnings: list[LegalProviderWarning] = Field(default_factory=list)

class LegalAuthorityDocument(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, use_enum_values=True)

    provider: LegalProviderSource = LegalProviderSource.indian_kanoon
    document_id: str = Field(min_length=1, max_length=120)
    title: str | None = Field(default=None, max_length=500)
    docsource: str | None = Field(default=None, max_length=240)
    court: str | None = Field(default=None, max_length=240)
    date: str | None = Field(default=None, max_length=40)
    body_html: str | None = None
    body_text: str | None = None
    citations: list[LegalCitationCandidate] = Field(default_factory=list)
    cited_by: list[LegalCitationCandidate] = Field(default_factory=list)
    trust_state: LegalProviderTrustState = (
        LegalProviderTrustState.ai_extracted_needs_review
    )
    source_warnings: list[LegalProviderWarning] = Field(default_factory=list)
