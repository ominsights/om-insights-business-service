"""Outbound query-proxy ports.

The Ask AI proxy is an orchestrator: it needs business lookup, entitlement,
rate-limit, usage, session persistence, document/project scope repositories,
and Context Engine. Keeping those as ports prevents the query service from
depending on the whole application container.
"""

from __future__ import annotations

from typing import Any, Protocol


class BusinessLookupPort(Protocol):
    """Business profile lookup needed for trusted query metadata."""

    def get_by_id(self, business_id: str) -> Any | None:
        """Return a business entity or None."""


class QueryDocumentScopePort(Protocol):
    """Document repository operations needed for query scoping."""

    def search_by_filename(
        self, business_id: str, filename: str, *, limit: int = 5
    ) -> list[dict[str, Any]]:
        """Search owned documents by filename."""

    def find_by_id(self, document_id: str, business_id: str) -> dict[str, Any] | None:
        """Return one owned document."""

    def find_by_ids(self, business_id: str, document_ids: list[str]) -> list[dict[str, Any]]:
        """Return owned documents for a trusted explicit scope."""

    def find_by_project(self, project_id: str, business_id: str) -> list[dict[str, Any]]:
        """Return documents linked to one project."""


class QueryProjectScopePort(Protocol):
    """Project repository operations needed for query scoping."""

    def find_by_id(self, project_id: str, business_id: str) -> dict[str, Any] | None:
        """Return one owned project."""


class EntitlementDecisionPort(Protocol):
    """Business Mode entitlement decision capability."""

    def can_perform(self, **kwargs: Any) -> Any:
        """Return an entitlement decision for one action."""

    def resolve_effective_plan(self, *args: Any, **kwargs: Any) -> tuple[Any, ...]:
        """Return the effective plan tuple used by Business Mode."""


class QueryRateLimitPort(Protocol):
    """Business Mode query rate-limit capability."""

    def check_and_increment(self, **kwargs: Any) -> Any:
        """Atomically check and increment a rate-limit window."""


class QueryUsageRecorderPort(Protocol):
    """Business Mode usage-recording capability."""

    def record_usage(self, **kwargs: Any) -> Any:
        """Record an entitled query usage event."""


class QueryTurnRecorderPort(Protocol):
    """Chat-session persistence capability used after successful CE responses."""

    def record_query_turn(self, **kwargs: Any) -> dict[str, Any]:
        """Persist a query turn or return a best-effort skip reason."""
