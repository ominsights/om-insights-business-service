"""Dispatch adapters that expose Legal workflows to generic core code."""

from __future__ import annotations

from typing import Any

from services.billing_entitlements.ports import CapacityResourceHandlerPort
from services.verticals.contracts import (
    RecordScopeResolutionError,
    RecordScopeResolverPort,
    VerticalAttentionCollectorPort,
)
from services.verticals.dispatch.registry import VerticalDispatchRegistration
from services.verticals.legal.capacity import LegalMatterCapacityHandler
from services.verticals.legal.container import get_legal_container
from services.verticals.legal.errors import LegalProviderError


class LegalAttentionCollector(VerticalAttentionCollectorPort):
    """Expose Legal dashboard attention without leaking Legal service internals."""

    domain = "legal"

    def collect_attention(self, business_id: str, *, limit: int) -> list[dict[str, Any]]:
        return get_legal_container().service.list_dashboard_attention(business_id, limit=limit)


class LegalMatterRecordScopeResolver(RecordScopeResolverPort):
    """Expose Legal matter scope resolution through the generic query contract."""

    scope_type = "matter"

    def build_context(self, *, business_id: str, record_id: str) -> dict[str, Any]:
        try:
            return get_legal_container().service.build_matter_record_ask_context(business_id, record_id)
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


def build_legal_capacity_handlers(core_container: Any) -> list[CapacityResourceHandlerPort]:
    """Build Legal-owned capacity handlers for Billing Entitlements plan changes."""

    legal_container = get_legal_container()
    return [
        LegalMatterCapacityHandler(
            legal_container.repository,
            core_container.billing_entitlements_resource_counter_service,
        )
    ]


def build_legal_dispatch_registration() -> VerticalDispatchRegistration:
    """Register Legal's generic in-process hooks with core dispatchers."""

    return VerticalDispatchRegistration(
        domain="legal",
        attention_collector_factory=LegalAttentionCollector,
        record_scope_resolver_factories=(LegalMatterRecordScopeResolver,),
        capacity_handlers_factory=build_legal_capacity_handlers,
    )
