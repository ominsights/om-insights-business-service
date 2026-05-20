"""Internal document-scope validation schemas."""

from __future__ import annotations

from pydantic import BaseModel, Field, field_validator


class DocumentScopeValidationRequest(BaseModel):
    """Validate CE/MCP document scope against one Business Service tenant."""

    document_ids: list[str] = Field(default_factory=list, max_length=100)
    project_id: str | None = Field(default=None, max_length=100)

    @field_validator("document_ids")
    @classmethod
    def normalize_document_ids(cls, values: list[str]) -> list[str]:
        seen: set[str] = set()
        normalized: list[str] = []
        for value in values or []:
            document_id = str(value or "").strip()
            if not document_id or document_id in seen:
                continue
            seen.add(document_id)
            normalized.append(document_id)
        return normalized

    @field_validator("project_id")
    @classmethod
    def normalize_project_id(cls, value: str | None) -> str | None:
        project_id = str(value or "").strip()
        return project_id or None
