"""
Knowledge Base Request/Response Models
=======================================

Pydantic models for Knowledge Base API endpoints.
"""

import hashlib
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator
from shared_layer.model.kb_contracts import StyleExtractionRequest as StyleExtractionRequest  # noqa: F401

from models.knowledge_base.entities import KBEntryType, KBScope

# ═══════════════════════════════════════════════════════════════════════════════
# CREATE
# ═══════════════════════════════════════════════════════════════════════════════


class CreateKBEntryRequest(BaseModel):
    """Request to create a Knowledge Base entry."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "entry_type": "style_guide",
                "title": "Client Response Style Guide",
                "description": "Preferred tone and formatting for client-facing responses",
                "content": (
                    "Use concise executive summaries, clear action items, " "and cite source documents when available."
                ),
                "scope": "business",
                "priority": 80,
                "auto_apply": True,
                "applicable_tools": [],
                "tags": ["style", "client-communication"],
            }
        }
    )

    # Classification
    entry_type: KBEntryType = Field(..., description="Type of KB entry")
    title: str = Field(..., min_length=2, max_length=200, description="Human-readable title")
    description: str = Field(default="", max_length=500, description="Brief description")

    # Content (text input — file upload is separate)
    content: str = Field(..., min_length=10, max_length=50000, description="Entry content (text/markdown)")
    content_format: str = Field(default="markdown", description="Content format: markdown, plain_text")

    # Scope
    scope: KBScope = Field(default=KBScope.BUSINESS, description="Applicability scope")
    scope_ref: Optional[str] = Field(
        None,
        max_length=100,
        description="Scope reference. Required for domain/subdomain/project/document_context scopes.",
    )

    # Behavior
    priority: int = Field(default=50, ge=0, le=100, description="Priority (0-100, higher = stronger preference)")
    auto_apply: bool = Field(default=True, description="Auto-inject into AI context")
    applicable_tools: List[str] = Field(
        default_factory=list, description="Tools this entry applies to (empty = all tools)"
    )

    # Metadata
    tags: List[str] = Field(default_factory=list, description="Tags for discoverability (max 10)")

    @field_validator("scope_ref")
    @classmethod
    def validate_scope_ref(cls, v, info):
        """scope_ref is required when scope is not 'business'."""
        scope = info.data.get("scope")
        if scope and scope != KBScope.BUSINESS and not v:
            raise ValueError(f"scope_ref is required when scope is '{scope}'")
        return v

    @field_validator("tags")
    @classmethod
    def validate_tags(cls, v: List[str]) -> List[str]:
        return [t.strip().lower() for t in v[:10] if t.strip()]

    @field_validator("applicable_tools")
    @classmethod
    def validate_applicable_tools(cls, v: List[str]) -> List[str]:
        return [t.strip() for t in v[:20] if t.strip()]

    @field_validator("content_format")
    @classmethod
    def validate_content_format(cls, v: str) -> str:
        valid = {"markdown", "plain_text"}
        if v not in valid:
            raise ValueError(f"content_format must be one of: {', '.join(sorted(valid))}")
        return v

    def compute_content_hash(self) -> str:
        """Compute SHA-256 hash of content for dedup/change detection."""
        return hashlib.sha256(self.content.encode("utf-8")).hexdigest()


# ═══════════════════════════════════════════════════════════════════════════════
# UPDATE
# ═══════════════════════════════════════════════════════════════════════════════


class UpdateKBEntryRequest(BaseModel):
    """Request to update a Knowledge Base entry. All fields optional."""

    # Classification
    title: Optional[str] = Field(None, min_length=2, max_length=200)
    description: Optional[str] = Field(None, max_length=500)

    # Content
    content: Optional[str] = Field(None, min_length=10, max_length=50000)
    content_format: Optional[str] = None

    # Scope
    scope: Optional[KBScope] = None
    scope_ref: Optional[str] = Field(None, max_length=100)

    # Behavior
    priority: Optional[int] = Field(None, ge=0, le=100)
    auto_apply: Optional[bool] = None
    applicable_tools: Optional[List[str]] = None

    # Metadata
    tags: Optional[List[str]] = None

    @field_validator("tags")
    @classmethod
    def validate_tags(cls, v):
        if v is None:
            return v
        return [t.strip().lower() for t in v[:10] if t.strip()]

    @field_validator("applicable_tools")
    @classmethod
    def validate_applicable_tools(cls, v):
        if v is None:
            return v
        return [t.strip() for t in v[:20] if t.strip()]

    @field_validator("content_format")
    @classmethod
    def validate_content_format(cls, v):
        if v is None:
            return v
        valid = {"markdown", "plain_text"}
        if v not in valid:
            raise ValueError(f"content_format must be one of: {', '.join(sorted(valid))}")
        return v


# ═══════════════════════════════════════════════════════════════════════════════
# RESOLVE (used by Context Engine)
# ═══════════════════════════════════════════════════════════════════════════════


class KBResolveRequest(BaseModel):
    """
    Request to resolve applicable KB entries for a context.

    Called by Context Engine during pre-LLM phase to get the right
    KB entries for the current interaction context.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "domain": "consulting",
                "subdomain": "management",
                "project_id": "project_abc",
                "active_tools": ["draft_generator"],
                "token_budget": 2000,
            }
        }
    )

    domain: Optional[str] = Field(None, description="Business domain")
    subdomain: Optional[str] = Field(None, description="Business subdomain")
    project_id: Optional[str] = Field(None, description="Current project ID")
    document_id: Optional[str] = Field(None, description="Current document ID")
    active_tools: List[str] = Field(default_factory=list, description="Currently active tool slugs")
    token_budget: int = Field(default=2000, ge=100, le=4000, description="Max tokens for KB context")
    entry_ids: List[str] = Field(
        default_factory=list,
        description="Explicit KB entries selected by the user; bypasses ambient auto-apply filtering",
    )
    auto_apply_only: bool = Field(default=False, description="When true, only resolve entries configured as auto-apply")
    entry_types: List[KBEntryType] = Field(
        default_factory=list, description="Optional entry type allow-list for conservative backend auto-selection"
    )
    max_entries: int = Field(default=8, ge=1, le=8, description="Maximum resolved entries to return")

    @field_validator("entry_ids")
    @classmethod
    def validate_entry_ids(cls, v: List[str]) -> List[str]:
        seen = set()
        clean = []
        for entry_id in v[:20]:
            normalized = str(entry_id).strip()
            if normalized and normalized not in seen:
                seen.add(normalized)
                clean.append(normalized)
        return clean


class KBResolveResponse(BaseModel):
    """Response from KB resolution — entries ready for context injection."""

    entries: List[dict] = Field(default_factory=list, description="Resolved KB entries with content loaded")
    total_tokens: int = Field(default=0, description="Total tokens consumed by entries")
    entries_available: int = Field(default=0, description="Total matching entries (before budget limit)")
    entries_returned: int = Field(default=0, description="Entries returned (after budget limit)")


# ═══════════════════════════════════════════════════════════════════════════════
# LIST
# ═══════════════════════════════════════════════════════════════════════════════


class KBTrackUsageRequest(BaseModel):
    """Request to track usage of KB entries."""

    entry_ids: List[str] = Field(..., description="List of KV entry IDs to track usage for")


class KBEntryListResponse(BaseModel):
    """Paginated list of KB entries."""

    items: List[dict] = Field(default_factory=list)
    total: int = Field(default=0)
    page: int = Field(default=1)
    page_size: int = Field(default=20)
    total_pages: int = Field(default=0)


class KBStatsResponse(BaseModel):
    """Usage statistics for KB entries."""

    total_entries: int = 0
    active_entries: int = 0
    by_type: dict = Field(default_factory=dict)
    by_scope: dict = Field(default_factory=dict)
    total_usage_count: int = 0
