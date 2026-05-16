"""Domain-neutral record-scope resolver registry for scoped Ask AI flows."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(slots=True)
class RecordScopeResolutionError(Exception):
    """Typed resolver failure safe for generic query routes to translate."""

    code: str
    message: str
    status_code: int = 503
    status: str = "resolver_error"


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
    if normalized_scope == "matter":
        return _build_legal_matter_record_scope(
            business_id=business_id, matter_id=record_id
        )
    raise RecordScopeResolutionError(
        code="UNSUPPORTED_RECORD_SCOPE",
        message="This record scope is not supported for Ask AI.",
        status_code=400,
        status="unsupported_scope",
    )


def _build_legal_matter_record_scope(
    *, business_id: str, matter_id: str
) -> dict[str, Any]:
    from adapters.verticals.legal.exceptions import LegalProviderError
    from services.verticals.legal.container import get_legal_container

    try:
        return get_legal_container().service.build_matter_record_ask_context(
            business_id, matter_id
        )
    except LegalProviderError as exc:
        raise RecordScopeResolutionError(
            code=getattr(exc, "code", "LEGAL_PROVIDER_ERROR"),
            message=getattr(exc, "user_message", None)
            or getattr(
                exc,
                "message",
                "The legal data provider is temporarily unavailable. Please try again later.",
            ),
            status_code=int(getattr(exc, "status_code", 503) or 503),
            status=getattr(exc, "status", "provider_error"),
        ) from exc
