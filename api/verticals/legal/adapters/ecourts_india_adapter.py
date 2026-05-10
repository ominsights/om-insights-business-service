"""eCourtsIndia court lifecycle provider adapter."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from hashlib import sha256
from typing import Any
from urllib.parse import parse_qs, urljoin, urlparse

import httpx

from api.verticals.legal.models import (
    CourtType,
    LegalChangeSignalDraft,
    LegalCourtImportSnapshot,
    LegalCourtOrderDraft,
    LegalMatterImportDraft,
    LegalProviderSource,
    LegalProviderTrustState,
    LegalProviderWarning,
    LegalTimelineEventDraft,
    is_disposed_court_status,
)
from config.settings import Settings

from .exceptions import LegalProviderError

logger = logging.getLogger(__name__)

SECRET_KEY_PARTS = (
    "token",
    "authorization",
    "api_key",
    "apikey",
    "password",
    "secret",
    "credential",
)


class EcourtsIndiaCourtDataAdapter:
    """HTTP adapter and normalizer for eCourtsIndia court data."""

    PROVIDER = LegalProviderSource.ecourts_india

    def __init__(self, settings: Settings):
        self._settings = settings
        self._base_url = settings.legal_ecourts_india_base_url.rstrip("/")
        self._timeout = settings.legal_ecourts_india_timeout_seconds

    async def fetch_case_by_cnr(
        self,
        cnr_number: str,
        *,
        request_id: str,
        include_raw: bool = False,
    ) -> dict[str, Any]:
        raw = await self._get(
            f"/api/partner/case/{cnr_number.strip()}",
            request_id=request_id,
        )
        return self._normalize_case_detail(raw, request_kind="case_by_cnr", include_raw=include_raw)

    async def search_cases(
        self,
        query: str,
        *,
        request_id: str,
        page: int = 1,
        include_raw: bool = False,
    ) -> dict[str, Any]:
        raw = await self._get(
            "/api/partner/search",
            request_id=request_id,
            params={"query": query, "page": page, "pageSize": 20},
        )
        data = self._response_data(raw)
        warnings = self._warnings_for_missing(data, [("results", "Search results were not present")])
        return {
            "results": data.get("results") or data.get("cases") or data.get("items") or [],
            "warnings": warnings,
            "snapshot": self._snapshot(
                raw=raw,
                normalized={"results": data.get("results") or data.get("cases") or data.get("items") or []},
                request_kind="case_search",
                include_raw=include_raw,
                warnings=warnings,
            ),
        }

    async def refresh_case(
        self,
        cnr_number: str,
        *,
        request_id: str,
        include_raw: bool = False,
    ) -> dict[str, Any]:
        raw = await self._request(
            "POST",
            f"/api/partner/case/{cnr_number.strip()}/refresh",
            request_id=request_id,
        )
        return self._normalize_case_detail(raw, request_kind="case_refresh", include_raw=include_raw)

    async def request_case_refresh(
        self,
        cnr_number: str,
        *,
        request_id: str,
        include_raw: bool = False,
    ) -> dict[str, Any]:
        raw = await self._request(
            "POST",
            f"/api/partner/case/{cnr_number.strip()}/refresh",
            request_id=request_id,
        )
        data = self._response_data(raw)
        retry_after_seconds = self._positive_int(
            self._first_present(data, ["retryAfterSeconds", "retry_after_seconds", "retryAfter"])
        ) or 10
        normalized = {
            "status": "refresh_requested",
            "cnr_number": cnr_number.strip().upper(),
            "retry_after_seconds": retry_after_seconds,
        }
        return {
            **normalized,
            "accepted": True,
            "warnings": [],
            "snapshot": self._snapshot(
                raw=raw,
                normalized=normalized,
                request_kind="case_refresh_request",
                include_raw=include_raw,
                warnings=[],
            ),
        }

    async def fetch_orders(
        self,
        cnr_number: str,
        *,
        request_id: str,
        include_raw: bool = False,
    ) -> dict[str, Any]:
        normalized = await self.fetch_case_by_cnr(
            cnr_number,
            request_id=request_id,
            include_raw=include_raw,
        )
        return {
            "orders": normalized["orders"],
            "warnings": normalized["warnings"],
            "snapshot": normalized["snapshot"],
        }

    async def fetch_cause_list(
        self,
        params: dict[str, Any],
        *,
        request_id: str,
        include_raw: bool = False,
    ) -> dict[str, Any]:
        raw = await self._get("/api/partner/causelist/search", request_id=request_id, params=params)
        data = self._response_data(raw)
        normalized = {"items": data.get("items") or data.get("results") or data.get("causeList") or []}
        return {
            **normalized,
            "warnings": [],
            "snapshot": self._snapshot(
                raw=raw,
                normalized=normalized,
                request_kind="cause_list",
                include_raw=include_raw,
                warnings=[],
            ),
        }

    async def fetch_court_structure(
        self,
        *,
        request_id: str,
        include_raw: bool = False,
    ) -> dict[str, Any]:
        raw = await self._get(
            "/api/CauseList/court-structure/states",
            request_id=request_id,
            auth_required=False,
        )
        data = self._response_data(raw)
        normalized = {"states": data.get("states") or data.get("items") or data}
        return {
            **normalized,
            "warnings": [],
            "snapshot": self._snapshot(
                raw=raw,
                normalized=normalized,
                request_kind="court_structure",
                include_raw=include_raw,
                warnings=[],
            ),
        }

    async def _get(
        self,
        path: str,
        *,
        request_id: str,
        params: dict[str, Any] | None = None,
        auth_required: bool = True,
    ) -> Any:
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
    ) -> Any:
        headers = {"Accept": "application/json", "X-Correlation-Id": request_id}
        request_params = dict(params or {})
        token = self._settings.legal_ecourts_india_api_token
        if auth_required and not token:
            raise LegalProviderError(
                code="LEGAL_PROVIDER_NOT_CONFIGURED",
                message="Court data provider is not configured for this environment.",
                provider=self.PROVIDER.value,
                status_code=503,
            )

        if auth_required:
            auth_mode = self._settings.legal_ecourts_india_auth_mode.strip().lower()
            if auth_mode == "query_param":
                request_params[self._settings.legal_ecourts_india_api_key_query_param] = token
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
                extra={"provider": self.PROVIDER.value, "request_id": request_id, "method": method},
            )
            raise LegalProviderError(
                code="LEGAL_PROVIDER_TIMEOUT",
                message="The court data provider timed out",
                provider=self.PROVIDER.value,
                status_code=504,
            ) from exc
        except httpx.RequestError as exc:
            logger.warning(
                "legal_provider_unavailable",
                extra={"provider": self.PROVIDER.value, "request_id": request_id, "method": method},
            )
            raise LegalProviderError(
                code="LEGAL_PROVIDER_UNAVAILABLE",
                message="The court data provider is unavailable",
                provider=self.PROVIDER.value,
                status_code=502,
            ) from exc

        return self._json_or_error(response, request_id=request_id, method=method)

    def _json_or_error(self, response: httpx.Response, *, request_id: str, method: str) -> Any:
        if response.status_code == 429:
            logger.warning(
                "legal_provider_rate_limited",
                extra={
                    "provider": self.PROVIDER.value,
                    "request_id": request_id,
                    "method": method,
                    "status_code": response.status_code,
                },
            )
            raise LegalProviderError(
                code="LEGAL_PROVIDER_RATE_LIMITED",
                message="The court data provider rate limit was reached",
                provider=self.PROVIDER.value,
                status_code=429,
                retry_after_seconds=self._retry_after(response),
            )
        if response.status_code == 404:
            logger.warning(
                "legal_provider_not_found",
                extra={
                    "provider": self.PROVIDER.value,
                    "request_id": request_id,
                    "method": method,
                    "status_code": response.status_code,
                },
            )
            raise LegalProviderError(
                code="LEGAL_PROVIDER_NOT_FOUND",
                message="The court record was not found",
                provider=self.PROVIDER.value,
                status_code=404,
            )
        if response.status_code >= 400:
            logger.warning(
                "legal_provider_http_error",
                extra={
                    "provider": self.PROVIDER.value,
                    "request_id": request_id,
                    "method": method,
                    "status_code": response.status_code,
                },
            )
            raise LegalProviderError(
                code="LEGAL_PROVIDER_BAD_RESPONSE",
                message="The court data provider returned an error",
                provider=self.PROVIDER.value,
                status_code=502,
            )
        try:
            payload = response.json()
        except ValueError as exc:
            logger.warning(
                "legal_provider_unreadable_response",
                extra={
                    "provider": self.PROVIDER.value,
                    "request_id": request_id,
                    "method": method,
                    "status_code": response.status_code,
                },
            )
            raise LegalProviderError(
                code="LEGAL_PROVIDER_BAD_RESPONSE",
                message="The court data provider returned an unreadable response",
                provider=self.PROVIDER.value,
                status_code=502,
            ) from exc
        if not isinstance(payload, (dict, list)):
            logger.warning(
                "legal_provider_unexpected_response",
                extra={
                    "provider": self.PROVIDER.value,
                    "request_id": request_id,
                    "method": method,
                    "status_code": response.status_code,
                    "payload_type": type(payload).__name__,
                },
            )
            raise LegalProviderError(
                code="LEGAL_PROVIDER_BAD_RESPONSE",
                message="The court data provider returned an unexpected response",
                provider=self.PROVIDER.value,
                status_code=502,
            )
        return payload

    def _normalize_case_detail(
        self,
        raw: dict[str, Any],
        *,
        request_kind: str,
        include_raw: bool,
    ) -> dict[str, Any]:
        data = self._response_data(raw)
        if self._looks_not_found(data):
            raise LegalProviderError(
                code="LEGAL_PROVIDER_NOT_FOUND",
                message="The court record was not found",
                provider=self.PROVIDER.value,
                status_code=404,
            )
        status_text = self._string(self._first_present(data, ["status", "caseStatus"]))
        is_disposed = is_disposed_court_status(status_text)
        warnings = self._warnings_for_missing_aliases(
            data,
            [
                (["cnr", "cnrNumber", "cino"], "CNR number was not present", "cnr"),
                (
                    ["nextDate", "next_date", "dateNextList", "nextHearingDate"],
                    "Next date was not present",
                    "next_date",
                ),
                (["caseType", "type", "caseTypeRaw"], "Case type was not present", "case_type"),
            ],
        )
        if is_disposed:
            warnings = [warning for warning in warnings if warning.field != "next_date"]
        matter = LegalMatterImportDraft(
            provider=self.PROVIDER,
            provider_request_id=self._provider_request_id(raw),
            cnr_number=self._string(self._first_present(data, ["cnr", "cnrNumber", "cino"])),
            court_type=self._court_type(data),
            court_name=self._string(self._first_present(data, ["courtName", "court", "establishmentName"])),
            case_type=self._string(self._first_present(data, ["caseType", "type"])),
            case_number=self._string(self._first_present(data, ["caseNumber", "caseNo", "registrationNumber"])),
            filing_number=self._string(self._first_present(data, ["filingNumber", "filingNo"])),
            registration_number=self._string(self._first_present(data, ["registrationNumber", "regNo"])),
            status=status_text,
            stage=self._string(
                self._first_present(data, ["stage", "caseStage", "stageOfCase", "stageOfCaseRaw", "purpose"])
            ),
            title=self._case_title(data),
            petitioners=self._string_list(self._first_present(data, ["petitioners", "petitioner", "appellants"])),
            respondents=self._string_list(self._first_present(data, ["respondents", "respondent"])),
            advocates=self._string_list(
                self._first_present(
                    data,
                    ["advocates", "advocate", "counsels", "petitionerAdvocates", "respondentAdvocates"],
                )
            ),
            acts_sections=self._string_list(
                self._first_present(data, ["acts", "actsSections", "actsAndSections", "sections"])
            ),
            next_date=None if is_disposed else self._string(
                self._first_present(data, ["nextDate", "next_date", "dateNextList", "nextHearingDate"])
            ),
            filing_date=self._string(self._first_present(data, ["filingDate", "filing_date"])),
            registration_date=self._string(self._first_present(data, ["registrationDate", "registration_date"])),
            source_warnings=warnings,
            trust_state=(
                LegalProviderTrustState.ai_extracted_needs_review
                if not warnings
                else LegalProviderTrustState.cannot_determine
            ),
        )
        timeline = self._timeline_events(data)
        orders = self._orders(data)
        change_signals = self._change_signals(matter, orders)
        normalized = {
            "matter": matter.model_dump(mode="json"),
            "timeline_events": [event.model_dump(mode="json") for event in timeline],
            "orders": [order.model_dump(mode="json") for order in orders],
            "obligation_candidates": [],
            "change_signals": [signal.model_dump(mode="json") for signal in change_signals],
        }
        return {
            "matter": matter,
            "timeline_events": timeline,
            "orders": orders,
            "obligation_candidates": [],
            "change_signals": change_signals,
            "warnings": warnings,
            "snapshot": self._snapshot(
                raw=raw,
                normalized=normalized,
                request_kind=request_kind,
                include_raw=include_raw,
                warnings=warnings,
            ),
        }

    def _timeline_events(self, data: dict[str, Any]) -> list[LegalTimelineEventDraft]:
        raw_events = self._first_present(
            data,
            [
                "hearingHistory",
                "historyOfCaseHearings",
                "businessOnDateEntries",
                "history",
                "caseHistory",
                "business",
            ],
        )
        if not isinstance(raw_events, list):
            return []
        events: list[LegalTimelineEventDraft] = []
        for index, item in enumerate(raw_events):
            if not isinstance(item, dict):
                continue
            event_date = self._string(
                self._first_present(item, ["date", "hearingDate", "businessDate", "businessOnDate"])
            )
            purpose = self._string(
                self._first_present(
                    item,
                    ["purpose", "purposeOfListing", "nextPurpose", "stage", "proceeding", "status"],
                )
            )
            judge = self._string(
                self._first_present(item, ["judge", "judgeName", "bench", "coram", "beforeHonorable"])
            )
            description_parts = [
                self._string(self._first_present(item, ["description", "remarks", "order", "business"])),
            ]
            if judge:
                description_parts.insert(0, f"Before: {judge}")
            description = " · ".join(part for part in description_parts if part) or None
            events.append(
                LegalTimelineEventDraft(
                    provider=self.PROVIDER,
                    event_type="court_hearing",
                    event_date=event_date,
                    title=purpose or "Court hearing",
                    description=description,
                    source_ref=f"hearing_history[{index}]",
                    confidence=0.7,
                )
            )
        return events

    def _orders(self, data: dict[str, Any]) -> list[LegalCourtOrderDraft]:
        raw_orders: list[Any] = []
        for key in ("judgmentOrders", "interimOrders", "orders", "orderDetails"):
            value = data.get(key)
            if isinstance(value, list):
                raw_orders.extend(value)

        # The provider's files.files section contains enriched versions of the same
        # orders (with markdown content and CNR-prefixed filenames). Merge this data
        # INTO the existing orders rather than creating duplicates.
        files_by_base_name: dict[str, dict[str, Any]] = {}
        if isinstance(data.get("files"), dict) and isinstance(data["files"].get("files"), list):
            for file_item in data["files"]["files"]:
                if not isinstance(file_item, dict):
                    continue
                pdf_file = self._string(file_item.get("pdfFile"))
                if pdf_file:
                    # Strip CNR prefix to get the base order filename
                    # e.g. "APGU000054682016-order-1.pdf" → "order-1.pdf"
                    base_name = self._strip_cnr_prefix(pdf_file)
                    files_by_base_name[base_name.lower()] = file_item

        if not raw_orders and not files_by_base_name:
            return []

        # If we have NO raw_orders but DO have files, use files as the source
        if not raw_orders and files_by_base_name:
            raw_orders = list(files_by_base_name.values())

        orders: list[LegalCourtOrderDraft] = []
        seen_order_keys: set[str] = set()
        for index, item in enumerate(raw_orders):
            if not isinstance(item, dict):
                continue
            order_url_source = self._first_present(
                item,
                [
                    "orderUrl",
                    "order_url",
                    "orderDetailsUrl",
                    "order_details_url",
                    "downloadUrl",
                    "download_url",
                    "pdfUrl",
                    "pdf_url",
                    "pdfFile",
                    "url",
                ],
            )
            order_url = self._safe_order_url(order_url_source)

            # Extract filename from this order entry
            filename = self._order_filename(item, order_url_source)

            # Try to merge enriched data from files.files section
            if filename and filename.lower() in files_by_base_name:
                enriched = files_by_base_name[filename.lower()]
                # Merge markdown content from the enriched version
                if not item.get("markdownContent") and enriched.get("markdownContent"):
                    item = {**item, "markdownContent": enriched["markdownContent"]}
                # Use the CNR-prefixed filename as the canonical provider filename
                # (this is what the order-md endpoint expects)
                cnr_filename = self._string(enriched.get("pdfFile"))
                if cnr_filename:
                    filename = cnr_filename

            # Extract a stable order_id — prefer explicit ID fields
            order_id = self._string(self._first_present(
                item,
                ["orderId", "order_id", "id", "orderNumber", "order_number"],
            ))
            if not order_id:
                order_id = filename or str(index)

            # Deduplicate by base filename (strip CNR prefix for comparison)
            dedup_key = self._strip_cnr_prefix(filename or order_id).lower()
            if dedup_key in seen_order_keys:
                continue
            seen_order_keys.add(dedup_key)

            text = self._first_present(item, ["markdownContent", "markdown", "text", "orderText"])

            orders.append(
                LegalCourtOrderDraft(
                    provider=self.PROVIDER,
                    order_id=order_id,
                    order_date=self._string(self._first_present(item, ["orderDate", "order_date", "date"])),
                    title=self._string(self._first_present(item, ["title", "orderType", "description"])),
                    filename=filename,
                    order_url=order_url,
                    text_available=bool(text),
                    text_excerpt=self._excerpt(text),
                    markdown_available=bool(self._first_present(item, ["markdownContent", "markdown"])),
                    source_ref=f"orders[{index}]",
                    trust_state=LegalProviderTrustState.ai_extracted_needs_review,
                )
            )
        return orders

    def _strip_cnr_prefix(self, filename: str) -> str:
        """Strip CNR number prefix from provider filenames.

        eCourtsIndia returns files with CNR-prefixed names like
        'APGU000054682016-order-1.pdf'. Strip the prefix to get the base
        order filename 'order-1.pdf' for dedup comparison.
        """
        import re as _re
        # CNR format: 16 alphanumeric chars followed by a dash
        stripped = _re.sub(r"^[A-Z0-9]{16}-", "", filename, count=1)
        return stripped if stripped else filename

    def _change_signals(
        self,
        matter: LegalMatterImportDraft,
        orders: list[LegalCourtOrderDraft],
    ) -> list[LegalChangeSignalDraft]:
        # Baseline import facts belong in matter/timeline/order state, not in
        # change signals. "Signal" means changed/new information requiring
        # review after a prior known state exists.
        return []

    def _snapshot(
        self,
        *,
        raw: Any,
        normalized: dict[str, Any],
        request_kind: str,
        include_raw: bool,
        warnings: list[LegalProviderWarning],
    ) -> LegalCourtImportSnapshot:
        return LegalCourtImportSnapshot(
            provider=self.PROVIDER,
            provider_request_id=self._provider_request_id(raw),
            request_kind=request_kind,
            request_hash=sha256(repr(normalized).encode("utf-8")).hexdigest(),
            normalized_payload=normalized,
            raw_payload=self._redact(raw) if include_raw else None,
            warnings=warnings,
            created_at=datetime.now(timezone.utc),
            redacted=True,
            stored=False,
        )

    def _response_data(self, raw: Any) -> dict[str, Any]:
        if not isinstance(raw, dict):
            return {"items": raw}
        data = raw.get("data", raw)
        if isinstance(data, dict) and isinstance(data.get("courtCaseData"), dict):
            merged = dict(data["courtCaseData"])
            for key in ("entityInfo", "files", "descriptions", "caseAiAnalysis"):
                if key in data:
                    merged[key] = data[key]
            return merged
        return data if isinstance(data, dict) else {"items": data}

    def _looks_not_found(self, data: dict[str, Any]) -> bool:
        if not data:
            return True
        status_text = str(self._first_present(data, ["status", "caseStatus", "message", "error"]) or "").lower()
        if any(marker in status_text for marker in ("not found", "no record", "no case", "not available")):
            return True
        meaningful = self._first_present(
            data,
            [
                "cnr",
                "cnrNumber",
                "cino",
                "caseNumber",
                "caseNo",
                "registrationNumber",
                "filingNumber",
                "caseType",
                "courtName",
                "petitioners",
                "petitioner",
                "respondents",
                "respondent",
                "hearingHistory",
                "historyOfCaseHearings",
                "judgmentOrders",
                "orders",
            ],
        )
        if meaningful in (None, "", []):
            items = data.get("items")
            results = data.get("results") or data.get("cases")
            return items == [] or results == [] or not data.keys() - {"items", "results", "cases", "message", "error"}
        return False

    def _provider_request_id(self, raw: Any) -> str | None:
        if not isinstance(raw, dict):
            return None
        meta = raw.get("meta")
        if isinstance(meta, dict):
            return self._string(meta.get("requestId") or meta.get("request_id"))
        return self._string(raw.get("requestId") or raw.get("request_id"))

    def _warnings_for_missing(self, data: dict[str, Any], checks: list[tuple[str, str]]) -> list[LegalProviderWarning]:
        warnings: list[LegalProviderWarning] = []
        for field, message in checks:
            if self._first_present(data, [field]) in (None, "", []):
                warnings.append(self._warning("FIELD_MISSING", message, field))
        return warnings

    def _warnings_for_missing_aliases(
        self,
        data: dict[str, Any],
        checks: list[tuple[list[str], str, str]],
    ) -> list[LegalProviderWarning]:
        warnings: list[LegalProviderWarning] = []
        for aliases, message, field in checks:
            if self._first_present(data, aliases) in (None, "", []):
                warnings.append(self._warning("FIELD_MISSING", message, field))
        return warnings

    # Disposed status detection is now in models.is_disposed_court_status

    def _warning(self, code: str, message: str, field: str | None = None) -> LegalProviderWarning:
        return LegalProviderWarning(
            code=code,
            message=message,
            field=field,
            trust_state=LegalProviderTrustState.cannot_determine,
        )

    def _court_type(self, data: dict[str, Any]) -> CourtType:
        text = " ".join(
            str(value).lower()
            for value in [
                self._first_present(data, ["courtType", "court_type"]),
                self._first_present(data, ["courtName", "court"]),
            ]
            if value
        )
        if "supreme" in text:
            return CourtType.supreme_court
        if "high court" in text or "hc" in text:
            return CourtType.high_court
        if "tribunal" in text:
            return CourtType.tribunal
        if "consumer" in text:
            return CourtType.consumer_forum
        if "nclt" in text:
            return CourtType.nclt
        if "district" in text or "court" in text or "chief judge" in text or "civil judge" in text:
            return CourtType.district_court
        return CourtType.other

    def _case_title(self, data: dict[str, Any]) -> str | None:
        case_title = self._first_present(data, ["caseTitle", "case_title"])
        if case_title:
            return self._string(case_title)
        petitioners = self._string_list(self._first_present(data, ["petitioners", "petitioner", "appellants"]))
        respondents = self._string_list(self._first_present(data, ["respondents", "respondent"]))
        if petitioners and respondents:
            return f"{petitioners[0]} vs {respondents[0]}"
        title = self._first_present(data, ["title"])
        if title:
            return self._string(title)
        return None

    def _safe_order_url(self, value: Any) -> str | None:
        raw_url = self._string(value)
        if not raw_url:
            return None
        if not urlparse(raw_url).scheme and not raw_url.startswith("/"):
            return None
        if not urlparse(raw_url).scheme:
            raw_url = urljoin(f"{self._base_url}/", raw_url.lstrip("/"))
        parsed = urlparse(raw_url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            return None
        provider_host = (urlparse(self._base_url).hostname or "").lower()
        host = (parsed.hostname or "").lower()
        if provider_host and host == provider_host:
            return raw_url
        if self._is_presigned_order_url(raw_url):
            return raw_url
        return None

    def _is_presigned_order_url(self, value: str) -> bool:
        parsed = urlparse(value)
        query = {key.lower() for key in parse_qs(parsed.query)}
        if {"x-amz-signature", "x-amz-credential"} & query:
            return True
        return "amazonaws.com" in parsed.netloc.lower() and bool(parsed.query)

    def _order_filename(self, item: dict[str, Any], order_url_source: Any) -> str | None:
        for value in [
            self._first_present(item, ["filename", "fileName", "pdfFile"]),
            order_url_source,
            self._first_present(item, ["orderUrl", "order_url"]),
            self._first_present(item, ["title"]),
        ]:
            filename = self._bare_pdf_filename(value)
            if filename:
                return filename
        return None

    def _bare_pdf_filename(self, value: Any) -> str | None:
        raw_value = self._string(value)
        if not raw_value:
            return None
        parsed = urlparse(raw_value)
        path = parsed.path if parsed.scheme else raw_value.split("?", 1)[0]
        filename = path.rsplit("/", 1)[-1].strip()
        if filename.lower().endswith(".pdf") and filename not in {".", ".."}:
            return filename
        return None

    def _first_present(self, data: dict[str, Any], keys: list[str]) -> Any:
        for key in keys:
            if key in data and data[key] not in (None, ""):
                return data[key]
        return None

    def _string_list(self, value: Any) -> list[str]:
        if value is None:
            return []
        if isinstance(value, dict):
            items = list(value.values())
        elif isinstance(value, list):
            items = value
        else:
            items = [value]
        normalized: list[str] = []
        for item in items:
            if isinstance(item, dict):
                text = self._string(self._first_present(item, ["name", "title", "value"]))
            else:
                text = self._string(item)
            if text:
                normalized.append(text)
        return normalized

    def _string(self, value: Any) -> str | None:
        if value is None:
            return None
        text = str(value).strip()
        return text or None

    def _positive_int(self, value: Any) -> int | None:
        if value is None:
            return None
        try:
            parsed = int(value)
        except (TypeError, ValueError):
            return None
        return parsed if parsed > 0 else None

    def _excerpt(self, value: Any, limit: int = 1800) -> str | None:
        text = self._string(value)
        if not text:
            return None
        return text[:limit]

    def _retry_after(self, response: httpx.Response) -> int | None:
        value = response.headers.get("Retry-After")
        if not value:
            return None
        try:
            return int(value)
        except ValueError:
            return None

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
