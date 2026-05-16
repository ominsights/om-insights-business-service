"""Domain-neutral record-scope resolver registry for scoped Ask AI flows."""

from __future__ import annotations

from typing import Any

from services.ports.inbound.verticals import (
    RecordScopeResolutionError,
    RecordScopeResolverPort,
)


def build_record_scope_context(
    *,
    scope_type: str,
    business_id: str,
    record_id: str,
) -> dict[str, Any]:
    """Resolve a scoped record context without exposing vertical internals to core routes."""
    normalized_scope = str(scope_type or "").strip().lower()
    # Keep this explicit while Legal is the only record-backed vertical scope.
    # Before adding another production scope, replace it with a registrar map.
    resolver = _record_scope_resolvers().get(normalized_scope)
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


def _record_scope_resolvers() -> dict[str, RecordScopeResolverPort]:
    from services.verticals.legal.ports import LegalMatterRecordScopeResolver

    resolver = LegalMatterRecordScopeResolver()
    return {resolver.scope_type: resolver}
