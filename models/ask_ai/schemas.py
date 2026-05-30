"""Request models for the Business Service Ask AI proxy.

These models describe the browser-facing `/v1/query` contract. The heavy
orchestration lives in `services.ask_ai.ask_ai_proxy_service` so route files can stay
thin and future agents can find Ask AI behavior in the service layer.
"""

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator


class RecordScopeSelector(BaseModel):
    """Generic user-selected record boundary for scoped Ask AI."""

    kind: str = Field(..., min_length=1, max_length=80)
    id: str = Field(..., min_length=1, max_length=160)
    domain: Optional[str] = Field(default=None, max_length=80)


class SelectedDocumentContext(BaseModel):
    """User-selected document context from the browser."""

    ids: list[str] = Field(default_factory=list, max_length=50)


class SelectedKnowledgeContext(BaseModel):
    """User-selected KB context from the browser."""

    entry_ids: list[str] = Field(default_factory=list, max_length=20)


class SelectedContextMutation(BaseModel):
    """Browser-visible context mutation for one Ask AI turn.

    The UI sends user intent only. Business Service validates the IDs, persists
    the resulting session scope, and translates it into CE filters/metadata.
    """

    action: Literal["add", "remove", "replace", "clear"]
    mode: Optional[Literal["general", "workspace", "documents", "record"]] = None
    documents: Optional[SelectedDocumentContext] = None
    record: Optional[RecordScopeSelector] = None
    knowledge: Optional[SelectedKnowledgeContext] = None
    origin: Optional[
        Literal["ask_ai_picker", "document_chat", "record_route", "workspace_toggle", "retry"]
    ] = None
    expected_scope_revision: Optional[int] = Field(default=None, ge=0)

    @model_validator(mode="after")
    def validate_context_shape(self) -> "SelectedContextMutation":
        if self.action == "clear":
            return self
        if self.mode == "documents" and not (self.documents and self.documents.ids):
            raise ValueError("documents mode requires document ids")
        if self.mode == "record" and not self.record:
            raise ValueError("record mode requires a record selector")
        return self


class AskAiRequest(BaseModel):
    """Proxy request forwarded to Context Engine after server-side scoping."""

    model_config = ConfigDict(extra="forbid")

    request_id: Optional[str] = None
    query: str = Field(..., min_length=1, description="User query")
    session_id: Optional[str] = None
    client_session_id: Optional[str] = Field(default=None, max_length=160)
    selected_context: Optional[SelectedContextMutation] = None
    selected_tools: Optional[list[str]] = None
    response_mode: Optional[str] = "auto"
    data_type: Optional[str] = None
    idempotency_key: Optional[str] = Field(None, max_length=100, description="Client-generated retry correlation key")
    debug: bool = False
