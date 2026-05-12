"""Provider contracts for legal court data and legal research."""

from __future__ import annotations

from typing import Any, Protocol


class LegalCourtDataProvider(Protocol):
    """Contract for court/case lifecycle providers."""

    async def fetch_case_by_cnr(
        self,
        cnr_number: str,
        *,
        request_id: str,
        include_raw: bool = False,
    ) -> dict[str, Any]:
        ...

    async def search_cases(
        self,
        query: str,
        *,
        request_id: str,
        page: int = 1,
        include_raw: bool = False,
    ) -> dict[str, Any]:
        ...

    async def refresh_case(
        self,
        cnr_number: str,
        *,
        request_id: str,
        include_raw: bool = False,
    ) -> dict[str, Any]:
        ...

    async def request_case_refresh(
        self,
        cnr_number: str,
        *,
        request_id: str,
        include_raw: bool = False,
    ) -> dict[str, Any]:
        ...

    async def fetch_orders(
        self,
        cnr_number: str,
        *,
        request_id: str,
        include_raw: bool = False,
    ) -> dict[str, Any]:
        ...

    def normalize_cached_case_detail(
        self,
        raw: dict[str, Any],
        *,
        request_kind: str = "cached_case_detail",
    ) -> dict[str, Any]:
        """Normalize a retained provider payload without making a provider call."""
        ...

    async def fetch_cause_list(
        self,
        params: dict[str, Any],
        *,
        request_id: str,
        include_raw: bool = False,
    ) -> dict[str, Any]:
        ...

    async def fetch_court_structure(
        self,
        *,
        request_id: str,
        include_raw: bool = False,
    ) -> dict[str, Any]:
        ...


class LegalResearchProvider(Protocol):
    """Contract for legal research and authority providers."""

    async def search_authorities(
        self,
        query: str,
        *,
        request_id: str,
        page: int = 0,
        include_raw: bool = False,
    ) -> dict[str, Any]:
        ...

    async def fetch_authority_document(
        self,
        document_id: str,
        *,
        request_id: str,
        include_raw: bool = False,
    ) -> dict[str, Any]:
        ...

    async def fetch_fragments(
        self,
        document_id: str,
        query: str,
        *,
        request_id: str,
        include_raw: bool = False,
    ) -> dict[str, Any]:
        ...

    def normalize_citation(self, raw_document: dict[str, Any]) -> list[Any]:
        ...
