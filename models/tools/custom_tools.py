"""Custom tool authoring models.

These models represent the Business Service control-plane contract. They are
separate from the MCP runtime Tool model on purpose: users author drafts here,
and only validated/compiled tools are published to ``mcp-server.tools``.
"""

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

VALID_TOOL_CATEGORIES = {"search", "analysis", "generation", "lookup", "info"}
VALID_OUTPUT_FORMATS = {"auto", "structured_report", "bullet_points", "table", "narrative"}


class CustomToolAuthoringPayload(BaseModel):
    """Business-facing custom tool fields collected by the UI wizard."""

    model_config = ConfigDict(extra="ignore")

    name: Optional[str] = Field(None, max_length=80)
    description: Optional[str] = Field(None, max_length=500)
    short_description: Optional[str] = Field(None, max_length=60)
    category: Optional[str] = None
    tags: List[str] = Field(default_factory=list, max_length=10)
    icon: Optional[str] = None
    usage_examples: List[str] = Field(default_factory=list, max_length=5)
    selection_hint: Optional[str] = Field(None, max_length=500)
    user_instruction: Optional[str] = Field(None, max_length=2000)
    similar_tools_note: Optional[str] = Field(None, max_length=300)
    output_format_hint: str = "auto"
    success_criteria: Optional[str] = Field(None, max_length=300)
    use_document_context: bool = False
    system_prompt: Optional[str] = Field(None, max_length=1000)
    model: str = "gpt-4.1-mini"
    temperature: float = Field(default=0.3, ge=0.0, le=1.0)
    max_tokens: int = Field(default=4000, ge=500, le=8000)

    @field_validator("category")
    @classmethod
    def validate_category(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return value
        normalized = value.strip().lower()
        if normalized not in VALID_TOOL_CATEGORIES:
            raise ValueError(f"Category must be one of: {', '.join(sorted(VALID_TOOL_CATEGORIES))}")
        return normalized

    @field_validator("output_format_hint")
    @classmethod
    def validate_output_format(cls, value: str) -> str:
        normalized = (value or "auto").strip()
        if normalized not in VALID_OUTPUT_FORMATS:
            raise ValueError(f"output_format_hint must be one of: {', '.join(sorted(VALID_OUTPUT_FORMATS))}")
        return normalized

    @field_validator("tags")
    @classmethod
    def validate_tags(cls, value: List[str]) -> List[str]:
        return [str(item).strip().lower() for item in value[:10] if str(item).strip()]

    @field_validator("usage_examples")
    @classmethod
    def validate_examples(cls, value: List[str]) -> List[str]:
        return [str(item).strip() for item in value[:5] if str(item).strip()]


class CreateCustomToolDraftRequest(BaseModel):
    """Create an editable draft. Drafts may be incomplete."""

    model_config = ConfigDict(extra="ignore")

    payload: CustomToolAuthoringPayload = Field(default_factory=CustomToolAuthoringPayload)
    source_tool_id: Optional[str] = Field(None, description="Published tool this draft edits, if any")


class UpdateCustomToolDraftRequest(BaseModel):
    """Update draft fields."""

    model_config = ConfigDict(extra="ignore")

    payload: CustomToolAuthoringPayload = Field(default_factory=CustomToolAuthoringPayload)


class ValidationIssue(BaseModel):
    """A structured validator issue suitable for direct UI rendering."""

    field: str
    code: str
    message: str


class CustomToolValidationResult(BaseModel):
    """Validation result returned by the Business Service quality gate."""

    ready_to_publish: bool
    score: int = Field(ge=0, le=100)
    blocking_issues: List[ValidationIssue] = Field(default_factory=list)
    warnings: List[ValidationIssue] = Field(default_factory=list)


class CustomToolDraftResponse(BaseModel):
    """Business Service draft response."""

    draft_id: str
    business_id: str
    user_id: str
    payload: Dict[str, Any]
    validation: Dict[str, Any]
    status: str = "draft"
    source_tool_id: Optional[str] = None
    published_tool_id: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    published_at: Optional[datetime] = None


# Published custom-tool request DTOs live beside the draft models because both
# describe the same authoring surface at different lifecycle stages.


class CreateCustomToolRequest(BaseModel):
    """
    Request to create a custom AI tool.

    The resulting tool document uses the EXACT same schema as system tools.
    Only `created_by` (user_id vs "system") and `business_id` differentiate them.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "name": "Document Compliance Checker",
                "description": (
                    "Analyze uploaded documents for compliance issues, missing information, "
                    "and potential risks specific to your practice area."
                ),
                "short_description": "Check document compliance",
                "category": "analysis",
                "tags": ["compliance", "review", "analysis"],
                "icon": "bar-chart",
                "usage_examples": ["Check if this document is compliant", "Find missing sections in this report"],
                "selection_hint": "Use when user asks about compliance checks, document review, or risk analysis.",
                "user_instruction": (
                    "Analyze the document for compliance issues, missing information, "
                    "and potential risks specific to your practice area."
                ),
                "system_prompt": "You are a senior professional with deep domain expertise.",
                "model": "gpt-4.1-mini",
                "temperature": 0.3,
                "max_tokens": 4000,
                "output_format_hint": "structured_report",
                "success_criteria": "A structured risk matrix with severity ratings per clause",
            }
        }
    )

    name: str = Field(..., min_length=3, max_length=80, description="Display name for the tool")
    description: str = Field(..., min_length=20, max_length=500, description="Full description of what the tool does")
    short_description: str = Field(..., min_length=10, max_length=60, description="One-liner for card display")
    category: str = Field(..., description="Tool category: search, analysis, generation, lookup, or info")
    tags: List[str] = Field(default_factory=list, max_length=10, description="Keywords for discoverability (max 10)")
    icon: str = Field(default="", description="Icon identifier (defaults by category)")
    usage_examples: List[str] = Field(default_factory=list, description="Example queries (max 5)")
    selection_hint: str = Field(default="", description="When should the AI auto-select this tool?")
    user_instruction: str = Field(
        ..., min_length=20, max_length=2000, description="Plain-language instruction for what the AI should do"
    )
    similar_tools_note: str = Field(default="", max_length=300, description="How this differs from similar tools")
    output_format_hint: str = Field(
        default="auto", description="Expected output format: auto, structured_report, bullet_points, table, narrative"
    )
    success_criteria: str = Field(
        default="",
        max_length=200,
        description="What a successful execution looks like",
    )
    use_document_context: bool = Field(
        default=False,
        description="Whether this tool should receive query-ranked uploaded document context when it runs",
    )
    prompt_template: Optional[str] = Field(
        None,
        min_length=50,
        description=(
            "The LLM prompt template. Use {query}, {evidence_chunks}, and {document_text} placeholders. "
            "Auto-assembled from user_instruction if not provided."
        ),
    )
    system_prompt: str = Field(default="", description="System prompt for LLM persona/expertise")
    model: str = Field(default="gpt-4.1-mini", description="LLM model to use")
    temperature: float = Field(
        default=0.3, ge=0.0, le=1.0, description="LLM temperature (0.0 = focused, 1.0 = creative)"
    )
    max_tokens: int = Field(default=4000, ge=500, le=8000, description="Maximum response length in tokens")

    @field_validator("category")
    @classmethod
    def validate_category(cls, v: str) -> str:
        valid = {"search", "analysis", "generation", "lookup", "info"}
        if v.lower() not in valid:
            raise ValueError(f"Category must be one of: {', '.join(sorted(valid))}")
        return v.lower()

    @field_validator("output_format_hint")
    @classmethod
    def validate_output_format(cls, v: str) -> str:
        valid = {"auto", "structured_report", "bullet_points", "table", "narrative"}
        if v not in valid:
            raise ValueError(f"output_format_hint must be one of: {', '.join(sorted(valid))}")
        return v

    @field_validator("tags")
    @classmethod
    def validate_tags(cls, v: List[str]) -> List[str]:
        return [t.strip().lower() for t in v[:10] if t.strip()]

    @field_validator("usage_examples")
    @classmethod
    def validate_examples(cls, v: List[str]) -> List[str]:
        return [e.strip() for e in v[:5] if e.strip()]


class UpdateCustomToolRequest(BaseModel):
    """
    Request to update a custom AI tool. All fields optional.
    Only provided fields are updated.
    """

    name: Optional[str] = Field(None, min_length=3, max_length=80)
    description: Optional[str] = Field(None, min_length=20, max_length=500)
    short_description: Optional[str] = Field(None, min_length=10, max_length=60)
    category: Optional[str] = None
    tags: Optional[List[str]] = None
    icon: Optional[str] = None
    usage_examples: Optional[List[str]] = None
    selection_hint: Optional[str] = None
    user_instruction: Optional[str] = Field(None, min_length=20, max_length=2000)
    similar_tools_note: Optional[str] = Field(None, max_length=300)
    output_format_hint: Optional[str] = None
    success_criteria: Optional[str] = Field(None, max_length=200)
    use_document_context: Optional[bool] = None
    prompt_template: Optional[str] = Field(None, min_length=50)
    system_prompt: Optional[str] = None
    model: Optional[str] = None
    temperature: Optional[float] = Field(None, ge=0.0, le=1.0)
    max_tokens: Optional[int] = Field(None, ge=500, le=8000)

    @field_validator("category")
    @classmethod
    def validate_category(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        valid = {"search", "analysis", "generation", "lookup", "info"}
        if v.lower() not in valid:
            raise ValueError(f"Category must be one of: {', '.join(sorted(valid))}")
        return v.lower()

    @field_validator("output_format_hint")
    @classmethod
    def validate_output_format(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        valid = {"auto", "structured_report", "bullet_points", "table", "narrative"}
        if v not in valid:
            raise ValueError(f"output_format_hint must be one of: {', '.join(sorted(valid))}")
        return v


# ═══════════════════════════════════════════════════════════════════════════════
# COMMON RESPONSES
# ═══════════════════════════════════════════════════════════════════════════════
