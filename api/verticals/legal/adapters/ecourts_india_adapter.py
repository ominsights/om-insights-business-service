"""eCourtsIndia court lifecycle provider adapter."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from hashlib import sha256
from typing import Any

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
            status=self._string(self._first_present(data, ["status", "caseStatus"])),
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
            next_date=self._string(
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
            events.append(
                LegalTimelineEventDraft(
                    provider=self.PROVIDER,
                    event_type="court_hearing",
                    event_date=event_date,
                    title=purpose or "Court hearing",
                    description=self._string(
                        self._first_present(item, ["description", "remarks", "order", "business"])
                    ),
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
        if isinstance(data.get("files"), dict) and isinstance(data["files"].get("files"), list):
            raw_orders.extend(data["files"]["files"])
        if not raw_orders:
            return []
        orders: list[LegalCourtOrderDraft] = []
        for index, item in enumerate(raw_orders):
            if not isinstance(item, dict):
                continue
            text = self._first_present(item, ["markdownContent", "markdown", "text", "orderText"])
            orders.append(
                LegalCourtOrderDraft(
                    provider=self.PROVIDER,
                    order_id=(
                        self._string(self._first_present(item, ["orderId", "id", "filename", "orderUrl", "pdfFile"]))
                        or str(index)
                    ),
                    order_date=self._string(self._first_present(item, ["orderDate", "date"])),
                    title=self._string(self._first_present(item, ["title", "orderType", "description"])),
                    filename=self._string(self._first_present(item, ["filename", "fileName", "orderUrl", "pdfFile"])),
                    order_url=self._string(self._first_present(item, ["orderUrl", "url", "downloadUrl"])),
                    text_available=bool(text),
                    text_excerpt=self._excerpt(text),
                    markdown_available=bool(self._first_present(item, ["markdownContent", "markdown"])),
                    source_ref=f"orders[{index}]",
                    trust_state=LegalProviderTrustState.ai_extracted_needs_review,
                )
            )
        return orders

    def _change_signals(
        self,
        matter: LegalMatterImportDraft,
        orders: list[LegalCourtOrderDraft],
    ) -> list[LegalChangeSignalDraft]:
        now = datetime.now(timezone.utc)
        signals: list[LegalChangeSignalDraft] = []
        if matter.next_date:
            signals.append(
                LegalChangeSignalDraft(
                    provider=self.PROVIDER,
                    change_kind="next_date_seen",
                    title="Next hearing date available",
                    description=f"Provider returned next date {matter.next_date}",
                    detected_at=now,
                    source_ref="matter.next_date",
                    new_value=matter.next_date,
                )
            )
        if orders:
            signals.append(
                LegalChangeSignalDraft(
                    provider=self.PROVIDER,
                    change_kind="orders_seen",
                    title="Court orders available",
                    description=f"Provider returned {len(orders)} order record(s)",
                    detected_at=now,
                    source_ref="orders",
                    new_value=len(orders),
                )
            )
        return signals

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
        title = self._first_present(data, ["title", "caseTitle"])
        if title:
            return self._string(title)
        petitioners = self._string_list(self._first_present(data, ["petitioners", "petitioner", "appellants"]))
        respondents = self._string_list(self._first_present(data, ["respondents", "respondent"]))
        if petitioners and respondents:
            return f"{petitioners[0]} vs {respondents[0]}"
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
