"""Context Engine outbound adapter.

Services ask for business outcomes; this adapter owns HTTP paths, timeouts,
headers, and transport error mapping for Context Engine calls.
"""

from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass
from typing import Any

import httpx
from shared_layer.logging import StructuredLogger

from config.settings import Settings
from services.context_engine.errors import (
    ContextEngineAdapterError,
    ContextEngineTimeoutError,
    ContextEngineUnavailableError,
)
from services.context_engine.ports import ContextEngineQueryPort, StructuredExtractionPort

logger = StructuredLogger.get_logger("business-service")
CE_REQUEST_ID_MAX_LENGTH = 100


@dataclass(frozen=True)
class ContextEngineHttpResult:
    """Raw-but-safe CE HTTP outcome for proxy-style routes."""

    status_code: int
    payload: dict[str, Any] | None
    text: str
    headers: dict[str, str]


class ContextEngineAdapter(StructuredExtractionPort, ContextEngineQueryPort):
    """HTTP adapter for Context Engine operations used by Business Service."""

    def __init__(
        self,
        settings: Settings,
        *,
        cache_timeout_seconds: float = 2.0,
        cache_attempts: int = 2,
        cache_retry_sleep_seconds: float = 0.05,
        style_timeout_seconds: float = 65.0,
    ):
        self._settings = settings
        self._base_url = settings.context_engine_url.rstrip("/")
        self._cache_timeout_seconds = cache_timeout_seconds
        self._cache_attempts = max(int(cache_attempts or 1), 1)
        self._cache_retry_sleep_seconds = max(float(cache_retry_sleep_seconds or 0), 0)
        query_budget = float(
            getattr(
                settings,
                "effective_context_engine_query_timeout_seconds",
                style_timeout_seconds,
            )
            or style_timeout_seconds
        )
        self._style_timeout_seconds = min(float(style_timeout_seconds), query_budget)
        structured_timeout = getattr(
            settings,
            "context_engine_structured_extraction_timeout_seconds",
            None,
        )
        self._structured_timeout_seconds = float(structured_timeout or query_budget)
        if getattr(settings, "is_strict_environment", False):
            self._structured_timeout_seconds = min(
                self._structured_timeout_seconds,
                query_budget,
            )

    def invalidate_cache(
        self,
        business_id: str,
        *,
        request_id: str | None = None,
        source: str = "ContextEngineAdapter",
    ) -> bool:
        """Best-effort cache invalidation. Never raises to callers."""
        headers = self._headers(request_id)
        last_error_type: str | None = None
        for attempt in range(1, self._cache_attempts + 1):
            try:
                with httpx.Client(timeout=self._cache_timeout_seconds) as client:
                    response = client.delete(
                        f"{self._base_url}/v1/context-engine/cache/{business_id}",
                        headers=headers,
                    )
                if response.status_code == 200:
                    logger.info(
                        "Context cache invalidated",
                        component=source,
                        operation="invalidate_context_cache",
                        business_id=business_id,
                        attempt=attempt,
                    )
                    return True
                last_error_type = f"HTTP_{response.status_code}"
            except Exception as exc:
                last_error_type = type(exc).__name__
            if attempt < self._cache_attempts:
                time.sleep(self._cache_retry_sleep_seconds)

        logger.warning(
            "Context cache invalidation failed (non-fatal)",
            component=source,
            operation="invalidate_context_cache",
            business_id=business_id,
            attempts=self._cache_attempts,
            error_type=last_error_type,
        )
        return False

    def extract_style(
        self,
        document_text: str,
        document_title: str = "Uploaded Document",
        *,
        request_id: str | None = None,
    ) -> dict[str, Any]:
        """Critical-path style extraction. Raises typed safe adapter errors."""
        try:
            response = httpx.post(
                f"{self._base_url}/v1/context-engine/extract-style",
                json={
                    "document_text": document_text,
                    "document_title": document_title,
                },
                headers=self._headers(request_id),
                timeout=self._style_timeout_seconds,
            )
            if response.status_code == 200:
                data = response.json()
                return data.get("data", {"entries": []})
            raise ContextEngineAdapterError("Style extraction service returned an error")
        except httpx.TimeoutException as exc:
            raise ContextEngineTimeoutError("Style extraction timed out") from exc
        except httpx.ConnectError as exc:
            raise ContextEngineUnavailableError("Style extraction service unavailable") from exc
        except httpx.RequestError as exc:
            raise ContextEngineAdapterError("Style extraction transport failed") from exc

    def extract_structured(
        self,
        payload: dict[str, Any],
        *,
        request_id: str | None = None,
    ) -> dict[str, Any]:
        """Generic structured extraction via CE pipeline."""
        safe_request_id = self._ce_safe_request_id(request_id or payload.get("request_id"))
        safe_payload = dict(payload)
        if safe_request_id:
            safe_payload["request_id"] = safe_request_id
        timeout_seconds = self._structured_request_timeout(payload)
        try:
            response = httpx.post(
                f"{self._base_url}/v1/context-engine/extract",
                json=safe_payload,
                headers=self._headers(safe_request_id),
                timeout=timeout_seconds,
            )
            if response.status_code == 200:
                data = response.json()
                if isinstance(data, dict) and not data.get("success", True):
                    result = data.get("data")
                    if isinstance(result, dict):
                        return result
                    raise ContextEngineAdapterError("Structured extraction pipeline failed")
                result = data.get("data", data)
                return result
            raise ContextEngineAdapterError("Structured extraction service returned an error")
        except httpx.TimeoutException as exc:
            raise ContextEngineTimeoutError("Structured extraction timed out") from exc
        except httpx.ConnectError as exc:
            raise ContextEngineUnavailableError("Structured extraction service unavailable") from exc
        except httpx.RequestError as exc:
            raise ContextEngineAdapterError("Structured extraction transport failed") from exc

    def _structured_request_timeout(self, payload: dict[str, Any]) -> float:
        """Honor explicit CE execution-policy deadlines for async workflows."""

        timeout_seconds = self._structured_timeout_seconds
        metadata = payload.get("metadata") if isinstance(payload, dict) else None
        policy = metadata.get("execution_policy") if isinstance(metadata, dict) else None
        if not isinstance(policy, dict):
            return timeout_seconds
        requested_deadlines = [
            policy.get("request_deadline_seconds"),
            policy.get("tool_stage_deadline_seconds"),
            policy.get("tool_execution_timeout_seconds"),
        ]
        numeric_deadlines: list[float] = []
        for value in requested_deadlines:
            try:
                numeric = float(value)
            except (TypeError, ValueError):
                continue
            if numeric > 0:
                numeric_deadlines.append(numeric)
        if not numeric_deadlines:
            return timeout_seconds
        # HTTP transport needs a small buffer above CE's own internal deadline
        # so CE can return a structured failed/degraded result instead of BS
        # cutting the socket first.
        return max(timeout_seconds, max(numeric_deadlines) + 15.0)

    async def execute_query_proxy(
        self,
        payload: dict[str, Any],
        *,
        timeout_seconds: float,
        request_id: str | None = None,
    ) -> ContextEngineHttpResult:
        """Proxy a browser-visible query while keeping HTTP transport here."""
        try:
            async with httpx.AsyncClient(timeout=timeout_seconds) as client:
                response = await client.post(
                    f"{self._base_url}/v1/context-engine",
                    json=payload,
                    headers=self._headers(request_id),
                )
            return self._http_result(response)
        except httpx.TimeoutException as exc:
            raise ContextEngineTimeoutError("Context Engine query timed out") from exc
        except httpx.RequestError as exc:
            raise ContextEngineUnavailableError("Context Engine query unavailable") from exc

    async def get_session_summary_proxy(
        self,
        session_id: str,
        *,
        business_id: str,
        user_id: str | None,
        timeout_seconds: float,
        request_id: str | None = None,
    ) -> ContextEngineHttpResult:
        """Proxy CE session-summary lookup while keeping URL/params here."""
        try:
            async with httpx.AsyncClient(timeout=timeout_seconds) as client:
                response = await client.get(
                    f"{self._base_url}/v1/context-engine/session/{session_id}/summary",
                    params={"business_id": business_id, "user_id": user_id},
                    headers=self._headers(request_id),
                )
            return self._http_result(response)
        except httpx.TimeoutException as exc:
            raise ContextEngineTimeoutError("Context Engine session summary timed out") from exc
        except httpx.RequestError as exc:
            raise ContextEngineUnavailableError("Context Engine session summary unavailable") from exc

    def _headers(self, request_id: str | None = None) -> dict[str, str]:
        headers = dict(self._settings.context_engine_auth_headers)
        if request_id:
            headers["X-Correlation-Id"] = self._ce_safe_request_id(request_id)
        return headers

    @staticmethod
    def _ce_safe_request_id(request_id: Any) -> str | None:
        """Return a CE-compatible correlation id for outbound requests.

        CE request models reject request_id values longer than 100 characters.
        Keep this protection in the adapter so every structured-extraction
        workflow gets the same boundary hardening, not only the Legal summary
        worker that first exposed the issue.
        """

        if request_id in (None, ""):
            return None
        value = str(request_id)
        if len(value) <= CE_REQUEST_ID_MAX_LENGTH:
            return value
        digest = hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]
        suffix = ""
        if ":" in value:
            candidate_suffix = value.rsplit(":", 1)[-1]
            if 0 < len(candidate_suffix) <= 32:
                suffix = f":{candidate_suffix}"
        head_length = CE_REQUEST_ID_MAX_LENGTH - len(digest) - 1 - len(suffix)
        return f"{value[:head_length]}:{digest}{suffix}"

    @staticmethod
    def _http_result(response: httpx.Response) -> ContextEngineHttpResult:
        """Convert an httpx response into a service-safe proxy result."""
        try:
            payload = response.json()
        except ValueError:
            payload = None
        return ContextEngineHttpResult(
            status_code=response.status_code,
            payload=payload,
            text=response.text or "",
            headers=dict(response.headers),
        )
