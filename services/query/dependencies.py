"""Typed dependency bundle for the Ask AI query proxy service.

`QueryProxyService` coordinates several core capabilities, but it should not
receive the entire root container. This bundle is intentionally shaped like the
few ports the proxy needs so future extraction can swap them for HTTP/event
clients without rewriting query business logic.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from services.ai.ports import ContextEngineQueryPort
from services.business_mode.ports import (
    EntitlementDecisionPort,
    QueryRateLimitPort,
    QueryUsageRecorderPort,
)
from services.business_profile.ports import BusinessLookupPort
from services.documents.ports import QueryDocumentScopePort, QueryProjectScopePort
from services.sessions.ports import QueryTurnRecorderPort

RecordScopeBuilder = Callable[..., dict[str, Any]]


@dataclass(slots=True)
class QueryProxyDependencies:
    """Ports consumed by the route-facing Ask AI proxy facade."""

    business_repo: BusinessLookupPort
    document_repo: QueryDocumentScopePort
    project_repo: QueryProjectScopePort
    context_engine_adapter: ContextEngineQueryPort
    entitlement_service: EntitlementDecisionPort
    rate_limit_service: QueryRateLimitPort
    usage_service: QueryUsageRecorderPort
    chat_session_service: QueryTurnRecorderPort | None = None
    scope_context_builder: RecordScopeBuilder | None = None

    # Compatibility aliases for helper modules that still use the old
    # container-shaped names. The concrete root container is no longer passed
    # into QueryProxyService; only this narrow bundle is.
    @property
    def business_mode_entitlement_service(self) -> EntitlementDecisionPort:
        return self.entitlement_service

    @property
    def business_mode_rate_limit_service(self) -> QueryRateLimitPort:
        return self.rate_limit_service

    @property
    def business_mode_usage_service(self) -> QueryUsageRecorderPort:
        return self.usage_service

    @classmethod
    def from_container(
        cls,
        container: Any,
        *,
        scope_context_builder: RecordScopeBuilder | None = None,
    ) -> "QueryProxyDependencies":
        """Build the narrow query bundle from the root application container."""

        return cls(
            business_repo=container.business_repo,
            document_repo=container.document_repo,
            project_repo=container.project_repo,
            context_engine_adapter=container.context_engine_adapter,
            entitlement_service=container.business_mode_entitlement_service,
            rate_limit_service=container.business_mode_rate_limit_service,
            usage_service=container.business_mode_usage_service,
            chat_session_service=container.chat_session_service,
            scope_context_builder=scope_context_builder,
        )


__all__ = ["QueryProxyDependencies", "RecordScopeBuilder"]
