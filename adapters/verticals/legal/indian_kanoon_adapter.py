"""Thin Indian Kanoon HTTP adapter.

This module is deliberately transport-only. It owns provider URL construction,
auth headers, timeout handling, HTTP status mapping, and JSON parsing. Legal
research meaning, citation normalization, trust labels, and snapshots live in
``services.verticals.legal.providers.indian_kanoon``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import httpx

from services.verticals.legal.errors import LegalProviderError

if TYPE_CHECKING:
    from services.verticals.legal.config import LegalVerticalSettings


class IndianKanoonLegalResearchAdapter:
    """Raw HTTP client for Indian Kanoon legal research APIs."""

    PROVIDER = "indian_kanoon"

    def __init__(self, settings: "LegalVerticalSettings"):
        self._settings = settings
        self._base_url = settings.indian_kanoon_base_url.rstrip("/")
        self._timeout = settings.indian_kanoon_timeout_seconds

    @property
    def base_url(self) -> str:
        """Provider base URL used by Legal-owned providers for source links."""
        return self._base_url

    async def search_authorities_raw(
        self,
        query: str,
        *,
        request_id: str,
        page: int = 0,
    ) -> dict[str, Any]:
        """Fetch raw authority search payloads."""
        return await self._post(
            "/search/",
            request_id=request_id,
            params={"formInput": query, "pagenum": page},
        )

    async def fetch_authority_document_raw(
        self,
        document_id: str,
        *,
        request_id: str,
    ) -> dict[str, Any]:
        """Fetch one raw authority document payload."""
        return await self._post(
            f"/doc/{document_id.strip()}/",
            request_id=request_id,
            params={"maxcites": 10, "maxcitedby": 10},
        )

    async def fetch_fragments_raw(
        self,
        document_id: str,
        query: str,
        *,
        request_id: str,
    ) -> dict[str, Any]:
        """Fetch raw document-fragment payloads for a query."""
        return await self._post(
            f"/docfragment/{document_id.strip()}/",
            request_id=request_id,
            params={"formInput": query},
        )

    async def _post(
        self,
        path: str,
        *,
        request_id: str,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        token = self._settings.indian_kanoon_api_token
        if not token:
            raise LegalProviderError(
                code="LEGAL_PROVIDER_NOT_CONFIGURED",
                message="Legal research provider is not configured for this environment.",
                provider=self.PROVIDER,
                status_code=503,
            )
        headers = {
            "Accept": "application/json",
            "Authorization": f"Token {token}",
            "X-Correlation-Id": request_id,
        }
        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                response = await client.post(
                    f"{self._base_url}{path}",
                    headers=headers,
                    params=params or {},
                )
        except httpx.TimeoutException as exc:
            raise LegalProviderError(
                code="LEGAL_PROVIDER_TIMEOUT",
                message="The legal research provider timed out",
                provider=self.PROVIDER,
                status_code=504,
            ) from exc
        except httpx.RequestError as exc:
            raise LegalProviderError(
                code="LEGAL_PROVIDER_UNAVAILABLE",
                message="The legal research provider is unavailable",
                provider=self.PROVIDER,
                status_code=502,
            ) from exc
        return self._json_or_error(response)

    def _json_or_error(self, response: httpx.Response) -> dict[str, Any]:
        """Parse successful JSON or raise a safe provider error."""
        if response.status_code == 429:
            raise LegalProviderError(
                code="LEGAL_PROVIDER_RATE_LIMITED",
                message="The legal research provider rate limit was reached",
                provider=self.PROVIDER,
                status_code=429,
                retry_after_seconds=self._retry_after(response),
            )
        if response.status_code == 403:
            raise LegalProviderError(
                code="LEGAL_PROVIDER_NOT_CONFIGURED",
                message="The legal research provider rejected the configured credentials",
                provider=self.PROVIDER,
                status_code=503,
            )
        if response.status_code == 404:
            raise LegalProviderError(
                code="LEGAL_PROVIDER_NOT_FOUND",
                message="The legal authority was not found",
                provider=self.PROVIDER,
                status_code=404,
            )
        if response.status_code >= 400:
            raise LegalProviderError(
                code="LEGAL_PROVIDER_BAD_RESPONSE",
                message="The legal research provider returned an error",
                provider=self.PROVIDER,
                status_code=502,
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise LegalProviderError(
                code="LEGAL_PROVIDER_BAD_RESPONSE",
                message="The legal research provider returned an unreadable response",
                provider=self.PROVIDER,
                status_code=502,
            ) from exc
        if not isinstance(payload, dict):
            raise LegalProviderError(
                code="LEGAL_PROVIDER_BAD_RESPONSE",
                message="The legal research provider returned an unexpected response",
                provider=self.PROVIDER,
                status_code=502,
            )
        return payload

    def _retry_after(self, response: httpx.Response) -> int | None:
        value = response.headers.get("Retry-After")
        if not value:
            return None
        try:
            return int(value)
        except ValueError:
            return None
