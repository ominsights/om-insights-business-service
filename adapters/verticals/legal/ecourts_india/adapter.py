"""Thin eCourts India HTTP adapter.

This adapter only speaks to the external provider: URL construction, auth,
timeouts, status mapping, and JSON parsing. Legal meaning/normalization belongs
to `services.verticals.legal.providers.ecourts_india`.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

import httpx

from services.verticals.legal.errors import LegalProviderError

if TYPE_CHECKING:
    from services.verticals.legal.config import LegalVerticalSettings

logger = logging.getLogger(__name__)


class EcourtsIndiaCourtDataAdapter:
    """Raw HTTP client for eCourtsIndia court data."""

    PROVIDER = "ecourts_india"

    def __init__(self, settings: "LegalVerticalSettings"):
        self._settings = settings
        self._base_url = settings.ecourts_india_base_url.rstrip("/")
        self._timeout = settings.ecourts_india_timeout_seconds

    @property
    def base_url(self) -> str:
        """Provider base URL used by Legal-owned providers for source links."""
        return self._base_url

    async def fetch_case_by_cnr_raw(
        self,
        cnr_number: str,
        *,
        request_id: str,
    ) -> dict[str, Any] | list[Any]:
        """Fetch raw case detail by CNR."""
        return await self._get(
            f"/api/partner/case/{quote(cnr_number.strip(), safe='')}",
            request_id=request_id,
        )

    async def search_cases_raw(
        self,
        query: str,
        *,
        request_id: str,
        page: int = 1,
    ) -> dict[str, Any] | list[Any]:
        """Search raw provider cases."""
        return await self._get(
            "/api/partner/search",
            request_id=request_id,
            params={"query": query, "page": page, "pageSize": 20},
        )

    async def refresh_case_raw(
        self,
        cnr_number: str,
        *,
        request_id: str,
    ) -> dict[str, Any] | list[Any]:
        """Request raw provider refresh response for a CNR."""
        return await self._request(
            "POST",
            f"/api/partner/case/{quote(cnr_number.strip(), safe='')}/refresh",
            request_id=request_id,
        )

    async def fetch_cause_list_raw(
        self,
        params: dict[str, Any],
        *,
        request_id: str,
    ) -> dict[str, Any] | list[Any]:
        """Fetch raw cause-list search payload."""
        return await self._get(
            "/api/partner/causelist/search",
            request_id=request_id,
            params=params,
        )

    async def fetch_court_structure_raw(
        self,
        *,
        request_id: str,
    ) -> dict[str, Any] | list[Any]:
        """Fetch raw court-structure metadata through the current partner path."""
        return await self._get(
            "/api/partner/causelist/court-structure/states",
            request_id=request_id,
        )

    async def _get(
        self,
        path: str,
        *,
        request_id: str,
        params: dict[str, Any] | None = None,
        auth_required: bool = True,
    ) -> dict[str, Any] | list[Any]:
        return await self._request(
            "GET",
            path,
            request_id=request_id,
            params=params,
            auth_required=auth_required,
        )

    async def _request(
        self,
        method: str,
        path: str,
        *,
        request_id: str,
        params: dict[str, Any] | None = None,
        auth_required: bool = True,
    ) -> dict[str, Any] | list[Any]:
        headers = {"Accept": "application/json", "X-Correlation-Id": request_id}
        request_params = dict(params or {})
        token = self._settings.ecourts_india_api_token
        if auth_required and not token:
            raise LegalProviderError(
                code="LEGAL_PROVIDER_NOT_CONFIGURED",
                message="Court data provider is not configured for this environment.",
                provider=self.PROVIDER,
                status_code=503,
            )

        if auth_required:
            auth_mode = self._settings.ecourts_india_auth_mode.strip().lower()
            if auth_mode == "query_param":
                request_params[self._settings.ecourts_india_api_key_query_param] = token
            elif auth_mode == "header":
                headers["X-API-Key"] = str(token)
            else:
                headers["Authorization"] = f"Bearer {token}"

        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                response = await client.request(
                    method,
                    f"{self._base_url}{path}",
                    headers=headers,
                    params=request_params,
                )
        except httpx.TimeoutException as exc:
            logger.warning(
                "legal_provider_timeout",
                extra={
                    "provider": self.PROVIDER,
                    "request_id": request_id,
                    "method": method,
                },
            )
            raise LegalProviderError(
                code="LEGAL_PROVIDER_TIMEOUT",
                message="The court data provider timed out",
                provider=self.PROVIDER,
                status_code=504,
            ) from exc
        except httpx.RequestError as exc:
            logger.warning(
                "legal_provider_unavailable",
                extra={
                    "provider": self.PROVIDER,
                    "request_id": request_id,
                    "method": method,
                },
            )
            raise LegalProviderError(
                code="LEGAL_PROVIDER_UNAVAILABLE",
                message="The court data provider is unavailable",
                provider=self.PROVIDER,
                status_code=502,
            ) from exc

        return self._json_or_error(response, request_id=request_id, method=method)

    def _json_or_error(
        self,
        response: httpx.Response,
        *,
        request_id: str,
        method: str,
    ) -> dict[str, Any] | list[Any]:
        """Parse provider JSON or raise a sanitized Legal provider error."""
        if response.status_code == 429:
            logger.warning(
                "legal_provider_rate_limited",
                extra={
                    "provider": self.PROVIDER,
                    "request_id": request_id,
                    "method": method,
                    "status_code": response.status_code,
                },
            )
            raise LegalProviderError(
                code="LEGAL_PROVIDER_RATE_LIMITED",
                message="The court data provider rate limit was reached",
                provider=self.PROVIDER,
                status_code=429,
                retry_after_seconds=self._retry_after(response),
            )
        if response.status_code == 404:
            logger.warning(
                "legal_provider_not_found",
                extra={
                    "provider": self.PROVIDER,
                    "request_id": request_id,
                    "method": method,
                    "status_code": response.status_code,
                },
            )
            raise LegalProviderError(
                code="LEGAL_PROVIDER_NOT_FOUND",
                message="The court record was not found",
                provider=self.PROVIDER,
                status_code=404,
            )
        if response.status_code >= 500:
            logger.warning(
                "legal_provider_http_unavailable",
                extra={
                    "provider": self.PROVIDER,
                    "request_id": request_id,
                    "method": method,
                    "status_code": response.status_code,
                },
            )
            raise LegalProviderError(
                code="LEGAL_PROVIDER_UNAVAILABLE",
                message="The court data provider is unavailable",
                provider=self.PROVIDER,
                status_code=502,
            )
        if response.status_code >= 400:
            logger.warning(
                "legal_provider_http_error",
                extra={
                    "provider": self.PROVIDER,
                    "request_id": request_id,
                    "method": method,
                    "status_code": response.status_code,
                },
            )
            raise LegalProviderError(
                code="LEGAL_PROVIDER_BAD_RESPONSE",
                message="The court data provider returned an error",
                provider=self.PROVIDER,
                status_code=502,
            )
        try:
            payload = response.json()
        except ValueError as exc:
            logger.warning(
                "legal_provider_unreadable_response",
                extra={
                    "provider": self.PROVIDER,
                    "request_id": request_id,
                    "method": method,
                    "status_code": response.status_code,
                },
            )
            raise LegalProviderError(
                code="LEGAL_PROVIDER_BAD_RESPONSE",
                message="The court data provider returned an unreadable response",
                provider=self.PROVIDER,
                status_code=502,
            ) from exc
        if not isinstance(payload, (dict, list)):
            logger.warning(
                "legal_provider_unexpected_response",
                extra={
                    "provider": self.PROVIDER,
                    "request_id": request_id,
                    "method": method,
                    "status_code": response.status_code,
                    "payload_type": type(payload).__name__,
                },
            )
            raise LegalProviderError(
                code="LEGAL_PROVIDER_BAD_RESPONSE",
                message="The court data provider returned an unexpected response",
                provider=self.PROVIDER,
                status_code=502,
            )
        return payload

    @staticmethod
    def _retry_after(response: httpx.Response) -> int | None:
        value = response.headers.get("Retry-After")
        if not value:
            return None
        try:
            return int(value)
        except ValueError:
            return None
