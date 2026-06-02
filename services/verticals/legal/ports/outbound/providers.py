"""Provider contracts for Legal court data and legal research.

The contract returns Legal-normalized provider results because Legal services
own what provider payloads mean. Transport adapters should return raw payloads;
Legal provider services compose those adapters with normalizers to implement
these ports.
"""

from __future__ import annotations

from typing import Any, Protocol


class EcourtsIndiaRawClientPort(Protocol):
    """Raw eCourts transport client consumed by Legal provider services."""

    @property
    def base_url(self) -> str:
        """Provider base URL used for source links."""

    async def fetch_case_by_cnr_raw(
        self,
        cnr_number: str,
        *,
        request_id: str,
    ) -> dict[str, Any] | list[Any]: ...

    async def search_cases_raw(
        self,
        query: str,
        *,
        request_id: str,
        page: int = 1,
    ) -> dict[str, Any] | list[Any]: ...

    async def refresh_case_raw(
        self,
        cnr_number: str,
        *,
        request_id: str,
    ) -> dict[str, Any] | list[Any]: ...

    async def fetch_cause_list_raw(
        self,
        params: dict[str, Any],
        *,
        request_id: str,
    ) -> dict[str, Any] | list[Any]: ...

    async def fetch_court_structure_raw(
        self,
        *,
        request_id: str,
    ) -> dict[str, Any] | list[Any]: ...


class LegalCourtDataProvider(Protocol):
    """Service-owned contract for court/case lifecycle providers."""

    async def fetch_case_by_cnr(
        self,
        cnr_number: str,
        *,
        request_id: str,
        include_raw: bool = False,
    ) -> dict[str, Any]: ...

    async def search_cases(
        self,
        query: str,
        *,
        request_id: str,
        page: int = 1,
        include_raw: bool = False,
    ) -> dict[str, Any]: ...

    async def refresh_case(
        self,
        cnr_number: str,
        *,
        request_id: str,
        include_raw: bool = False,
    ) -> dict[str, Any]: ...

    async def refresh_case_detail(
        self,
        cnr_number: str,
        *,
        request_id: str,
        include_raw: bool = False,
        freshness_baseline: dict[str, Any] | None = None,
    ) -> dict[str, Any]: ...

    async def fetch_case_detail_after_refresh(
        self,
        cnr_number: str,
        *,
        request_id: str,
        include_raw: bool = False,
        freshness_baseline: dict[str, Any] | None = None,
    ) -> dict[str, Any]: ...

    async def request_case_refresh(
        self,
        cnr_number: str,
        *,
        request_id: str,
        include_raw: bool = False,
        freshness_baseline: dict[str, Any] | None = None,
    ) -> dict[str, Any]: ...

    async def fetch_orders(
        self,
        cnr_number: str,
        *,
        request_id: str,
        include_raw: bool = False,
    ) -> dict[str, Any]: ...

    def normalize_retained_case_detail(
        self,
        raw: dict[str, Any],
        *,
        request_kind: str = "retained_case_detail",
    ) -> dict[str, Any]:
        """Normalize a retained provider payload without making a provider call."""
        ...

    async def fetch_cause_list(
        self,
        params: dict[str, Any],
        *,
        request_id: str,
        include_raw: bool = False,
    ) -> dict[str, Any]: ...

    async def fetch_court_structure(
        self,
        *,
        request_id: str,
        include_raw: bool = False,
    ) -> dict[str, Any]: ...


class LegalResearchProvider(Protocol):
    """Service-owned contract for legal research and authority providers."""

    async def search_authorities(
        self,
        query: str,
        *,
        request_id: str,
        page: int = 0,
        include_raw: bool = False,
    ) -> dict[str, Any]: ...

    async def fetch_authority_document(
        self,
        document_id: str,
        *,
        request_id: str,
        include_raw: bool = False,
    ) -> dict[str, Any]: ...

    async def fetch_fragments(
        self,
        document_id: str,
        query: str,
        *,
        request_id: str,
        include_raw: bool = False,
    ) -> dict[str, Any]: ...

    def normalize_citation(self, raw_document: dict[str, Any]) -> list[Any]: ...
