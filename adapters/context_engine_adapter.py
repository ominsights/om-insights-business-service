"""Context Engine outbound adapter.

Services ask for business outcomes; this adapter owns HTTP paths, timeouts,
headers, and transport error mapping for Context Engine calls.
"""

from __future__ import annotations

from typing import Any

import httpx

from config.settings import Settings
from shared_layer.logging import StructuredLogger

logger = StructuredLogger.get_logger("business-service")


class ContextEngineAdapterError(Exception):
	"""Base error for safe Context Engine adapter failures."""


class ContextEngineTimeoutError(ContextEngineAdapterError):
	"""Raised when a critical Context Engine call times out."""


class ContextEngineUnavailableError(ContextEngineAdapterError):
	"""Raised when Context Engine cannot be reached."""


class ContextEngineAdapter:
	"""HTTP adapter for Context Engine operations used by Business Service."""

	def __init__(
		self,
		settings: Settings,
		*,
		cache_timeout_seconds: float = 2.0,
		style_timeout_seconds: float = 65.0,
	):
		self._settings = settings
		self._base_url = settings.context_engine_url.rstrip("/")
		self._cache_timeout_seconds = cache_timeout_seconds
		query_budget = float(
			getattr(settings, "effective_context_engine_query_timeout_seconds", style_timeout_seconds)
			or style_timeout_seconds
		)
		self._style_timeout_seconds = min(float(style_timeout_seconds), query_budget)

	def invalidate_cache(
		self,
		business_id: str,
		*,
		request_id: str | None = None,
		source: str = "ContextEngineAdapter",
	) -> bool:
		"""Best-effort cache invalidation. Never raises to callers."""
		headers = self._headers(request_id)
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
				)
				return True
			logger.warning(
				"Context cache invalidation returned non-200",
				component=source,
				operation="invalidate_context_cache",
				business_id=business_id,
				status_code=response.status_code,
			)
			return False
		except Exception as exc:
			logger.warning(
				"Context cache invalidation failed (non-fatal)",
				component=source,
				operation="invalidate_context_cache",
				business_id=business_id,
				error_type=type(exc).__name__,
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
		"""Generic structured extraction via CE pipeline. Raises typed safe adapter errors.

		The payload shape is defined by the calling vertical service. CE treats
		the `query` field as an opaque prompt and orchestrates the pipeline.
		"""
		try:
			response = httpx.post(
				f"{self._base_url}/v1/context-engine/extract",
				json=payload,
				headers=self._headers(request_id),
				timeout=self._settings.effective_context_engine_query_timeout_seconds,
			)
			if response.status_code == 200:
				data = response.json()
				# Structured extraction callers own the degradation contract.
				# A typed CE failure envelope is still data: return it so the
				# vertical service can complete the extraction run honestly.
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

	def _headers(self, request_id: str | None = None) -> dict[str, str]:
		headers = dict(self._settings.context_engine_auth_headers)
		if request_id:
			headers["X-Correlation-Id"] = request_id
		return headers
