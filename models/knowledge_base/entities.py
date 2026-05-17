"""
Knowledge Base Models
=====================

Data models for Knowledge Base entries — reusable templates, preferences,
style guides, and instructions that shape AI outputs across the product.

KB entries are NOT regular documents. They are:
  - Applied (injected into context), not searched (via vector similarity)
  - Scoped (business → domain → subdomain → project → document)
  - Budget-controlled (hard token limits prevent prompt bloat)
"""

from datetime import datetime, timezone
from enum import Enum
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field


class KBEntryType(str, Enum):
    """Taxonomy of Knowledge Base entry types. Determines if Ambient vs Selective."""

    # Ambient (Always-on policies injected into metamemory)
    POLICY = "policy"  # Hard organizational rules
    STYLE_GUIDE = "style_guide"  # Tone, voice, formatting rules
    TERMINOLOGY = "terminology"  # Glossary, preferred terms

    # Selective (Heavy contracts passed as schema only when tools request them)
    TEMPLATE_SCHEMA = "template_schema"  # Structural blueprint for drafts
    CHECKLIST = "checklist"  # Compliance/review checklists
    EXEMPLAR = "exemplar"  # Gold-standard output examples
    BOILERPLATE = "boilerplate"  # Standard clauses, disclaimers


class KBEntryStatus(str, Enum):
    """Activation Lifecycle State Machine."""

    DRAFT = "draft"
    PROCESSING = "processing"
    ACTIVE = "active"
    SUPERSEDED = "superseded"
    ARCHIVED = "archived"
    FAILED_VALIDATION = "failed_validation"


class KBScope(str, Enum):
    """Scope levels for KB entry applicability (broadest → narrowest)."""

    BUSINESS = "business"  # Applies to all AI interactions
    DOMAIN = "domain"  # Applies to a specific domain (e.g., "legal")
    SUBDOMAIN = "subdomain"  # Applies to a subdomain (e.g., "litigation")
    PROJECT = "project"  # Applies within a specific project
    DOCUMENT_CONTEXT = "document_context"  # Applies to a specific document


class KBEntryResponse(BaseModel):
    """API response model for a Knowledge Base entry."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "entry_id": "kb_a1b2c3d4e5f6",
                "business_id": "sharma_advisory_hyd_001",
                "entry_type": "style_guide",
                "title": "Client Response Style Guide",
                "description": "Preferred tone and formatting for client responses",
                "scope": "business",
                "scope_ref": None,
                "content_preview": "Use concise executive summaries...",
                "token_count": 450,
                "priority": 80,
                "status": "active",
                "auto_apply": True,
                "applicable_tools": [],
                "tags": ["style", "client-communication"],
                "source_filename": "client_response_style.md",
                "version": 1,
                "usage_count": 42,
                "created_at": "2026-04-01T10:00:00Z",
                "updated_at": "2026-04-02T15:30:00Z",
            }
        }
    )

    entry_id: str = Field(..., description="Unique entry identifier")
    business_id: str = Field(..., description="Owning business ID")

    # Classification
    entry_type: KBEntryType = Field(..., description="Type of KB entry")
    title: str = Field(..., description="Human-readable title")
    description: str = Field(default="", description="Brief description of the entry")

    # Scope
    scope: KBScope = Field(..., description="Applicability scope level")
    scope_ref: Optional[str] = Field(None, description="Scope reference value (domain name, project_id, etc.)")

    # Content
    content_preview: str = Field(default="", description="First ~200 chars of content for list views")
    token_count: int = Field(default=0, description="Pre-computed token count for budget allocation")
    content_format: str = Field(default="markdown", description="Content format: markdown, plain_text, structured_json")

    # Behavior & State
    priority: int = Field(default=50, ge=0, le=100, description="Priority for context injection (0-100)")
    status: KBEntryStatus = Field(
        default=KBEntryStatus.DRAFT, description="Current lifecycle state (requires activation)"
    )
    auto_apply: bool = Field(default=False, description="Whether this is an Ambient (always-on) or Selective entry")
    applicable_tools: List[str] = Field(default_factory=list, description="Tools this entry selectively applies to")

    # Metadata
    tags: List[str] = Field(default_factory=list, description="Tags for discoverability")
    source_filename: Optional[str] = Field(None, description="Original filename if uploaded from file")
    version: int = Field(default=1, description="Version number (increments on content edit)")

    # Analytics
    usage_count: int = Field(default=0, description="Number of times applied to AI context")
    last_used_at: Optional[datetime] = Field(None, description="Last time entry was used in AI context")

    # Lifecycle
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    created_by: Optional[str] = Field(None, description="User ID of creator")
