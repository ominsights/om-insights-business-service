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
