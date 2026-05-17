"""Legal-owned Indian Kanoon provider interpretation.

The raw adapter talks to Indian Kanoon. This provider decides what the response
means for OmInsights Legal: result models, citation candidates, warnings,
trust states, and redacted support snapshots.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from hashlib import sha256
from typing import TYPE_CHECKING, Any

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
from services.verticals.legal.providers.redaction import redact_secret_values

if TYPE_CHECKING:
    from adapters.verticals.legal.indian_kanoon_adapter import (
        IndianKanoonLegalResearchAdapter,
    )


class IndianKanoonLegalResearchProvider:
    """Normalize Indian Kanoon raw payloads into Legal research results."""

    PROVIDER = LegalProviderSource.indian_kanoon

    def __init__(self, client: "IndianKanoonLegalResearchAdapter"):
        self._client = client
        self._base_url = client.base_url

    async def search_authorities(
        self,
        query: str,
        *,
        request_id: str,
        page: int = 0,
        include_raw: bool = False,
    ) -> dict[str, Any]:
        raw = await self._client.search_authorities_raw(
            query,
            request_id=request_id,
            page=page,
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
        raw = await self._client.fetch_authority_document_raw(
            document_id,
            request_id=request_id,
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
        raw = await self._client.fetch_fragments_raw(
            document_id,
            query,
            request_id=request_id,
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
        """Extract citation candidates from a retained provider document."""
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
        return redact_secret_values(value)
