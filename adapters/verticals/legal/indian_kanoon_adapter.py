"""Indian Kanoon legal research provider adapter."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from hashlib import sha256
from typing import TYPE_CHECKING, Any

import httpx

from models.verticals.legal import (
    LegalAuthorityDocument,
    LegalAuthorityFragment,
    LegalAuthoritySearchResult,
    LegalCitationCandidate,
    LegalCourtImportSnapshot,
    LegalProviderSource,
    LegalProviderTrustState,
    LegalProviderWarning,
)

from .exceptions import LegalProviderError

if TYPE_CHECKING:
    from services.verticals.legal.config import LegalVerticalSettings

SECRET_KEY_PARTS = (
    "token",
    "authorization",
    "api_key",
    "apikey",
    "password",
    "secret",
    "credential",
)


class IndianKanoonLegalResearchAdapter:
    """HTTP adapter and normalizer for Indian Kanoon legal research APIs."""

    PROVIDER = LegalProviderSource.indian_kanoon

    def __init__(self, settings: "LegalVerticalSettings"):
        self._settings = settings
        self._base_url = settings.indian_kanoon_base_url.rstrip("/")
        self._timeout = settings.indian_kanoon_timeout_seconds

    async def search_authorities(
        self,
        query: str,
        *,
        request_id: str,
        page: int = 0,
        include_raw: bool = False,
    ) -> dict[str, Any]:
        raw = await self._get(
            "/search/",
            request_id=request_id,
            params={"formInput": query, "pagenum": page},
        )
        data = self._response_data(raw)
        raw_docs = data.get("docs") if isinstance(data.get("docs"), list) else []
        results = [
            self._search_result(doc) for doc in raw_docs if isinstance(doc, dict)
        ]
        warnings: list[LegalProviderWarning] = []
        if not results:
            warnings.append(
                self._warning(
                    "NO_RESULTS", "No authority search results were returned", "docs"
                )
            )
        return {
            "results": results,
            "found": data.get("found"),
            "categories": data.get("categories") or [],
            "warnings": warnings,
            "snapshot": self._snapshot(
                raw=raw,
                normalized={
                    "results": [result.model_dump(mode="json") for result in results],
                    "found": data.get("found"),
                },
                request_kind="authority_search",
                include_raw=include_raw,
                warnings=warnings,
            ),
        }

    async def fetch_authority_document(
        self,
        document_id: str,
        *,
        request_id: str,
        include_raw: bool = False,
    ) -> dict[str, Any]:
        raw = await self._get(
            f"/doc/{document_id.strip()}/",
            request_id=request_id,
            params={"maxcites": 10, "maxcitedby": 10},
        )
        data = self._response_data(raw)
        document = self._document(document_id, data)
        return {
            "document": document,
            "warnings": document.source_warnings,
            "snapshot": self._snapshot(
                raw=raw,
                normalized=document.model_dump(mode="json"),
                request_kind="authority_document",
                include_raw=include_raw,
                warnings=document.source_warnings,
            ),
        }

    async def fetch_fragments(
        self,
        document_id: str,
        query: str,
        *,
        request_id: str,
        include_raw: bool = False,
    ) -> dict[str, Any]:
        raw = await self._get(
            f"/docfragment/{document_id.strip()}/",
            request_id=request_id,
            params={"formInput": query},
        )
        data = self._response_data(raw)
        fragment = LegalAuthorityFragment(
            provider=self.PROVIDER,
            document_id=str(data.get("tid") or document_id),
            title=self._string(data.get("title")),
            query=query,
            headline=self._string(data.get("headline")),
            fragment_html=self._string(data.get("doc") or data.get("fragment")),
            trust_state=LegalProviderTrustState.ai_extracted_needs_review,
        )
        warnings: list[LegalProviderWarning] = []
        if not fragment.headline and not fragment.fragment_html:
            warnings.append(
                self._warning(
                    "FRAGMENT_MISSING", "Document fragment was not present", "fragment"
                )
            )
            fragment.source_warnings = warnings
            fragment.trust_state = LegalProviderTrustState.cannot_determine
        return {
            "fragment": fragment,
            "warnings": warnings,
            "snapshot": self._snapshot(
                raw=raw,
                normalized=fragment.model_dump(mode="json"),
                request_kind="authority_fragment",
                include_raw=include_raw,
                warnings=warnings,
            ),
        }

    def normalize_citation(
        self, raw_document: dict[str, Any]
    ) -> list[LegalCitationCandidate]:
        citations: list[LegalCitationCandidate] = []
        for key in ("citeList", "citedbyList", "cites", "citedby"):
            raw_items = raw_document.get(key)
            if not isinstance(raw_items, list):
                continue
            citations.extend(
                self._citation(item) for item in raw_items if isinstance(item, dict)
            )
        if citations:
            return citations
        text = " ".join(
            str(raw_document.get(key) or "")
            for key in ("title", "docsource", "citation")
        )
        matches = re.findall(r"\b\d{4}\s+[A-Z][A-Z .()]*\s+\d+\b", text)
        return [
            LegalCitationCandidate(
                provider=self.PROVIDER,
                citation=match,
                trust_state=LegalProviderTrustState.ai_extracted_needs_review,
            )
            for match in matches
        ]

    async def _get(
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
                provider=self.PROVIDER.value,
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
                provider=self.PROVIDER.value,
                status_code=504,
            ) from exc
        except httpx.RequestError as exc:
            raise LegalProviderError(
                code="LEGAL_PROVIDER_UNAVAILABLE",
                message="The legal research provider is unavailable",
                provider=self.PROVIDER.value,
                status_code=502,
            ) from exc
        return self._json_or_error(response)

    def _json_or_error(self, response: httpx.Response) -> dict[str, Any]:
        if response.status_code == 429:
            raise LegalProviderError(
                code="LEGAL_PROVIDER_RATE_LIMITED",
                message="The legal research provider rate limit was reached",
                provider=self.PROVIDER.value,
                status_code=429,
                retry_after_seconds=self._retry_after(response),
            )
        if response.status_code == 403:
            raise LegalProviderError(
                code="LEGAL_PROVIDER_NOT_CONFIGURED",
                message="The legal research provider rejected the configured credentials",
                provider=self.PROVIDER.value,
                status_code=503,
            )
        if response.status_code == 404:
            raise LegalProviderError(
                code="LEGAL_PROVIDER_NOT_FOUND",
                message="The legal authority was not found",
                provider=self.PROVIDER.value,
                status_code=404,
            )
        if response.status_code >= 400:
            raise LegalProviderError(
                code="LEGAL_PROVIDER_BAD_RESPONSE",
                message="The legal research provider returned an error",
                provider=self.PROVIDER.value,
                status_code=502,
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise LegalProviderError(
                code="LEGAL_PROVIDER_BAD_RESPONSE",
                message="The legal research provider returned an unreadable response",
                provider=self.PROVIDER.value,
                status_code=502,
            ) from exc
        if not isinstance(payload, dict):
            raise LegalProviderError(
                code="LEGAL_PROVIDER_BAD_RESPONSE",
                message="The legal research provider returned an unexpected response",
                provider=self.PROVIDER.value,
                status_code=502,
            )
        return payload

    def _search_result(self, raw: dict[str, Any]) -> LegalAuthoritySearchResult:
        document_id = str(raw.get("tid") or raw.get("docid") or raw.get("id") or "")
        warnings: list[LegalProviderWarning] = []
        if not document_id:
            warnings.append(
                self._warning(
                    "DOCUMENT_ID_MISSING", "Document id was not present", "document_id"
                )
            )
        if not raw.get("docsource"):
            warnings.append(
                self._warning(
                    "COURT_SOURCE_MISSING", "Court/source was not present", "docsource"
                )
            )
        return LegalAuthoritySearchResult(
            provider=self.PROVIDER,
            document_id=document_id or "unknown",
            title=self._string(raw.get("title")) or "Untitled authority",
            headline=self._string(raw.get("headline")),
            docsource=self._string(raw.get("docsource")),
            court=self._string(raw.get("docsource")),
            date=self._string(raw.get("publishdate") or raw.get("date")),
            citations=self._string_list(raw.get("cites")),
            url=f"{self._base_url}/doc/{document_id}/" if document_id else None,
            trust_state=(
                LegalProviderTrustState.ai_extracted_needs_review
                if not warnings
                else LegalProviderTrustState.cannot_determine
            ),
            source_warnings=warnings,
        )

    def _document(
        self, document_id: str, raw: dict[str, Any]
    ) -> LegalAuthorityDocument:
        warnings: list[LegalProviderWarning] = []
        if not raw.get("doc"):
            warnings.append(
                self._warning(
                    "DOCUMENT_BODY_MISSING", "Document body was not present", "doc"
                )
            )
        if not raw.get("title"):
            warnings.append(
                self._warning(
                    "TITLE_MISSING", "Document title was not present", "title"
                )
            )
        return LegalAuthorityDocument(
            provider=self.PROVIDER,
            document_id=str(raw.get("tid") or document_id),
            title=self._string(raw.get("title")),
            docsource=self._string(raw.get("docsource")),
            court=self._string(raw.get("docsource")),
            date=self._string(raw.get("publishdate") or raw.get("date")),
            body_html=self._string(raw.get("doc")),
            citations=[
                self._citation(item)
                for item in self._first_list(raw, ["citeList", "cites"])
                if isinstance(item, dict)
            ],
            cited_by=[
                self._citation(item)
                for item in self._first_list(raw, ["citedbyList", "citedby"])
                if isinstance(item, dict)
            ],
            trust_state=(
                LegalProviderTrustState.ai_extracted_needs_review
                if not warnings
                else LegalProviderTrustState.cannot_determine
            ),
            source_warnings=warnings,
        )

    def _citation(self, raw: dict[str, Any]) -> LegalCitationCandidate:
        document_id = self._string(raw.get("tid") or raw.get("docid") or raw.get("id"))
        title = self._string(raw.get("title"))
        citation = self._string(raw.get("citation") or raw.get("cite"))
        warnings: list[LegalProviderWarning] = []
        if not citation and not title:
            warnings.append(
                self._warning(
                    "CITATION_MISSING", "Citation text was not present", "citation"
                )
            )
        return LegalCitationCandidate(
            provider=self.PROVIDER,
            citation=citation,
            title=title,
            document_id=document_id,
            court=self._string(raw.get("docsource")),
            date=self._string(raw.get("publishdate") or raw.get("date")),
            source_ref=document_id,
            trust_state=(
                LegalProviderTrustState.ai_extracted_needs_review
                if not warnings
                else LegalProviderTrustState.cannot_determine
            ),
            source_warnings=warnings,
        )

    def _snapshot(
        self,
        *,
        raw: dict[str, Any],
        normalized: dict[str, Any],
        request_kind: str,
        include_raw: bool,
        warnings: list[LegalProviderWarning],
    ) -> LegalCourtImportSnapshot:
        return LegalCourtImportSnapshot(
            provider=self.PROVIDER,
            provider_request_id=None,
            request_kind=request_kind,
            request_hash=sha256(repr(normalized).encode("utf-8")).hexdigest(),
            normalized_payload=normalized,
            raw_payload=self._redact(raw) if include_raw else None,
            warnings=warnings,
            created_at=datetime.now(timezone.utc),
            redacted=True,
            stored=False,
        )

    def _response_data(self, raw: dict[str, Any]) -> dict[str, Any]:
        return raw.get("data") if isinstance(raw.get("data"), dict) else raw

    def _warning(
        self, code: str, message: str, field: str | None = None
    ) -> LegalProviderWarning:
        return LegalProviderWarning(
            code=code,
            message=message,
            field=field,
            trust_state=LegalProviderTrustState.cannot_determine,
        )

    def _retry_after(self, response: httpx.Response) -> int | None:
        value = response.headers.get("Retry-After")
        if not value:
            return None
        try:
            return int(value)
        except ValueError:
            return None

    def _first_list(self, data: dict[str, Any], keys: list[str]) -> list[Any]:
        for key in keys:
            value = data.get(key)
            if isinstance(value, list):
                return value
        return []

    def _string_list(self, value: Any) -> list[str]:
        if value is None:
            return []
        items = value if isinstance(value, list) else [value]
        return [text for item in items if (text := self._string(item))]

    def _string(self, value: Any) -> str | None:
        if value is None:
            return None
        text = str(value).strip()
        return text or None

    def _redact(self, value: Any) -> Any:
        if isinstance(value, dict):
            redacted: dict[str, Any] = {}
            for key, item in value.items():
                key_lower = str(key).lower()
                if any(secret in key_lower for secret in SECRET_KEY_PARTS):
                    redacted[key] = "[REDACTED]"
                else:
                    redacted[key] = self._redact(item)
            return redacted
        if isinstance(value, list):
            return [self._redact(item) for item in value]
        return value
