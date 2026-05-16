"""Request models for the Business Service AI query proxy.

These models describe the browser-facing `/v1/query` contract. The heavy
orchestration lives in `services.query.query_proxy_service` so route files can stay
thin and future agents can find query behavior in the service layer.
"""

from typing import Any, Optional

from pydantic import BaseModel, Field


class RecordScopeSelector(BaseModel):
    """Generic user-selected record boundary for scoped Ask AI."""

    kind: str = Field(..., min_length=1, max_length=80)
    id: str = Field(..., min_length=1, max_length=160)
    domain: Optional[str] = Field(default=None, max_length=80)


class QueryProxyRequest(BaseModel):
    """Proxy request forwarded to Context Engine after server-side scoping."""

    request_id: Optional[str] = None
    query: str = Field(..., min_length=1, description="User query")
    session_id: Optional[str] = None
    record_scope: Optional[RecordScopeSelector] = None
    matter_id: Optional[str] = None
    project_id: Optional[str] = None
    domain: Optional[str] = None
    tier: Optional[str] = None
    active_tools: Optional[list] = None
    document_filenames: Optional[list] = None
    response_mode: Optional[str] = "auto"
    data_type: Optional[str] = None
    idempotency_key: Optional[str] = Field(
        None, max_length=100, description="Client-generated retry correlation key"
    )
    filters: Optional[dict[str, Any]] = None
    metadata: Optional[dict[str, Any]] = None
    debug: bool = False
