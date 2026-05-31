"""Typed dependency bundle for the Ask AI proxy service.

`AskAiProxyService` coordinates several core capabilities, but it should not
receive the entire root container. This bundle is intentionally shaped like the
few ports the proxy needs so future extraction can swap them for HTTP/event
clients without rewriting Ask AI business logic.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from services.billing_entitlements.ports import (
    EntitlementDecisionPort,
    QueryRateLimitPort,
    QueryUsageRecorderPort,
)
from services.business_profile.ports import BusinessLookupPort
from services.chat_sessions.ports import QueryTurnRecorderPort
from services.context_engine.ports import ContextEngineQueryPort
from services.documents.ports import QueryDocumentScopePort, QueryProjectScopePort

RecordScopeBuilder = Callable[..., dict[str, Any]]


@dataclass(frozen=True, slots=True)
class AskAiDependencies:
    """Ports consumed by the route-facing Ask AI proxy facade."""

    business_repo: BusinessLookupPort
    document_repo: QueryDocumentScopePort
    project_repo: QueryProjectScopePort
    context_engine_adapter: ContextEngineQueryPort
    entitlement_service: EntitlementDecisionPort
    rate_limit_service: QueryRateLimitPort
    usage_service: QueryUsageRecorderPort
    chat_session_service: QueryTurnRecorderPort | None = None
    knowledge_base_repo: Any | None = None
    scope_context_builder: RecordScopeBuilder | None = None

    @classmethod
    def from_container(
        cls,
        container: Any,
        *,
        scope_context_builder: RecordScopeBuilder | None = None,
    ) -> "AskAiDependencies":
        """Build the narrow Ask AI bundle from the root application container."""

        billing_entitlements = container.billing_entitlements
        return cls(
            business_repo=container.business_repo,
            document_repo=container.document_repo,
            project_repo=container.project_repo,
            context_engine_adapter=container.context_engine_adapter,
            entitlement_service=billing_entitlements.entitlement_service,
            rate_limit_service=billing_entitlements.rate_limit_service,
            usage_service=billing_entitlements.usage_service,
            chat_session_service=container.chat_session_service,
            knowledge_base_repo=container.knowledge_base_repo,
            scope_context_builder=scope_context_builder,
        )


__all__ = ["AskAiDependencies", "RecordScopeBuilder"]
