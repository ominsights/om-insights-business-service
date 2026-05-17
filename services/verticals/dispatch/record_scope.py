"""Domain-neutral record-scope resolver registry for scoped Ask AI flows."""

from __future__ import annotations

from typing import Any

from services.verticals.contracts import (
    RecordScopeResolutionError,
)
from services.verticals.dispatch.registry import record_scope_resolvers


def build_record_scope_context(
    *,
    scope_type: str,
    business_id: str,
    record_id: str,
) -> dict[str, Any]:
    """Resolve a scoped record context without exposing vertical internals to core routes."""
    normalized_scope = str(scope_type or "").strip().lower()
    resolver = record_scope_resolvers().get(normalized_scope)
    if resolver:
        return resolver.build_context(
            business_id=business_id,
            record_id=record_id,
        )
    raise RecordScopeResolutionError(
        code="UNSUPPORTED_RECORD_SCOPE",
        message="This record scope is not supported for Ask AI.",
        status_code=400,
        status="unsupported_scope",
    )
